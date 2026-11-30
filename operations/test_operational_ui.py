from pathlib import Path
import re

from django import forms
from django.contrib.staticfiles import finders
from django.test import TestCase
from django.urls import reverse

from operations import forms as operational_forms
from operations._test_helpers import (
    make_department,
    make_material,
    make_need,
    make_po,
    make_pr,
    make_quotation,
    make_supplier,
    make_user,
)
from operations.models import (
    AuditLog,
    Material,
    MaterialNeed,
    PurchaseOrder,
    PurchaseRequest,
)


FORM_SELECT_FIELDS = {
    operational_forms.MaterialNeedForm: {"material", "department"},
    operational_forms.PurchaseRequestForm: {"material_need"},
    operational_forms.QuotationForm: {"purchase_request", "supplier"},
    operational_forms.PurchaseOrderForm: {"purchase_request", "quotation"},
    operational_forms.DeliveryForm: {"purchase_order"},
    operational_forms.InvoiceForm: {"purchase_order", "delivery"},
    operational_forms.IssueSlipForm: {"material", "department", "material_need"},
    operational_forms.StockAdjustmentForm: {"material"},
}

RADIO_ONLY_FORMS = [
    operational_forms.ODMDecisionForm,
    operational_forms.POReviewForm,
    operational_forms.POApprovalForm,
    operational_forms.AccountingReviewForm,
    operational_forms.AcknowledgeIssueForm,
]


class OperationalComboboxInventoryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.department = make_department()
        cls.users = {
            "enduser": make_user("combo_enduser", "enduser-maintenance-lead", cls.department),
            "pr": make_user("combo_pr", "pr-creator", cls.department),
            "specialist": make_user("combo_specialist", "procurement-specialist", cls.department),
            "sic": make_user("combo_sic", "sic-stockroom-gr-creator", cls.department),
            "dct": make_user("combo_dct", "dct", cls.department),
            "sysadmin": make_user("combo_sysadmin", "system-administrator", cls.department),
        }

    def _tag_for(self, html, marker):
        index = html.index(marker)
        start = html.rfind("<", 0, index)
        end = html.index(">", index)
        return html[start:end + 1]

    def test_every_rendered_operational_form_has_the_expected_select_fields(self):
        for form_class, expected in FORM_SELECT_FIELDS.items():
            with self.subTest(form=form_class.__name__):
                form = form_class()
                actual = {
                    name
                    for name, field in form.fields.items()
                    if isinstance(field.widget, forms.Select)
                }
                self.assertEqual(actual, expected)

    def test_action_forms_are_radio_groups_not_native_selects(self):
        for form_class in RADIO_ONLY_FORMS:
            with self.subTest(form=form_class.__name__):
                form = form_class()
                for field in form.fields.values():
                    self.assertNotIsInstance(field.widget, forms.Select)

    def test_unused_select_quotation_form_still_uses_a_select_for_future_use(self):
        form = operational_forms.SelectQuotationForm(None)
        self.assertIsInstance(form.fields["quotation"].widget, forms.Select)

    def test_create_form_pages_mark_and_load_the_operational_combobox(self):
        cases = [
            ("enduser", "needs", "", {"material", "description", "unit", "department"}),
            ("pr", "requests", "", {"material_need"}),
            ("specialist", "quotations", "", {"purchase_request", "supplier"}),
            ("specialist", "orders", "", {"purchase_request", "quotation"}),
            ("sic", "deliveries", "", {"purchase_order"}),
            ("sic", "issues", "", {"material", "department", "material_need"}),
            ("sic", "stock", "", {"material"}),
            ("dct", "invoices", "", {"purchase_order", "delivery"}),
        ]
        for user_key, module, query, fields in cases:
            self.client.force_login(self.users[user_key])
            response = self.client.get(
                reverse("form_page", args=[module]) + query
            )
            with self.subTest(module=module, query=query):
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "data-operational-form")
                self.assertContains(response, "operational.js")
                self.assertContains(response, "operational.css")
                for field in fields:
                    self.assertContains(response, f'name="{field}"')
                select_ids = re.findall(
                    r'<select[^>]*\bid="([^"]+)"', response.content.decode()
                )
                self.assertEqual(len(select_ids), len(set(select_ids)))

    def test_initial_material_need_page_is_one_inline_form_with_hidden_fields(self):
        self.client.force_login(self.users["enduser"])
        response = self.client.get(reverse("form_page", args=["needs"]))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()

        self.assertContains(response, "data-need-form")
        self.assertContains(response, "Standard material")
        self.assertContains(response, "Non-standard material")
        self.assertContains(response, 'data-need-type-fields="standard"')
        self.assertContains(response, 'data-need-type-fields="non_standard"')
        self.assertIn(
            "hidden",
            self._tag_for(html, 'data-need-type-fields="standard"'),
        )
        self.assertIn(
            "hidden",
            self._tag_for(html, 'data-need-type-fields="non_standard"'),
        )
        self.assertIn(
            "disabled",
            self._tag_for(html, 'data-need-branch-fields="standard"'),
        )
        self.assertIn(
            "disabled",
            self._tag_for(html, 'data-need-branch-fields="non_standard"'),
        )
        self.assertIn(
            "hidden",
            self._tag_for(html, "data-need-shared-block"),
        )
        self.assertIn(
            "disabled",
            self._tag_for(html, "data-need-shared-fields"),
        )
        self.assertIn("hidden", self._tag_for(html, "data-need-footer"))
        self.assertIn("disabled", self._tag_for(html, "data-final-submit"))
        self.assertContains(response, 'name="material"')
        self.assertContains(response, 'name="description"')
        self.assertContains(response, 'name="unit"')
        self.assertContains(response, 'name="department"')
        self.assertNotRegex(html, r'name="item_type"\s+value="standard"\s+checked')
        self.assertNotRegex(html, r'name="item_type"\s+value="non_standard"\s+checked')

        for marker in [
            "Continue",
            "data-continue-type",
            "data-branch-next",
            "data-branch-back",
            "data-shared-next",
            "data-shared-back",
            "data-change-type",
            "data-need-wizard",
            "data-initial-type",
            "data-initial-step",
            "form-progress",
            "step-check",
        ]:
            self.assertNotIn(marker, html)

        form_start = html.index("data-operational-form")
        form_end = html.index("</form>", form_start)
        main_form = html[form_start:form_end]
        self.assertEqual(main_form.count('type="submit"'), 1)
        final_start = main_form.index("data-need-footer")
        final_end = main_form.index("</div>", final_start)
        final_actions = main_form[final_start:final_end]
        self.assertIn("hidden", final_actions)
        self.assertEqual(final_actions.count('type="submit"'), 1)
        self.assertEqual(final_actions.count(">Cancel</a>"), 1)
        self.assertIn("data-once", final_actions)
        self.assertEqual(MaterialNeed.objects.count(), 0)

    def test_material_need_quantity_step_tracks_exact_count_unit(self):
        material = make_material(code="MAT-WHOLE", name="Whole material", unit="pcs")
        make_material(code="MAT-FRACTION", name="Fraction material", unit="m")
        self.client.force_login(self.users["enduser"])

        response = self.client.get(reverse("form_page", args=["needs"]))
        html = response.content.decode()

        self.assertRegex(
            html,
            rf'<option[^>]*value="{material.pk}"[^>]*data-unit="pcs"|'
            rf'<option[^>]*data-unit="pcs"[^>]*value="{material.pk}"',
        )
        self.assertIn(
            'data-count-units="pc,pcs,ea,box,cartridge,sheet,pair,roll"',
            html,
        )
        self.assertRegex(html, r'name="quantity"[^>]*step="0\.01"')

    def test_invalid_standard_post_keeps_type_values_and_one_footer(self):
        material = make_material(code="MAT-PRESERVE", name="Preserved bearing")
        self.client.force_login(self.users["enduser"])
        response = self.client.post(
            reverse("form_page", args=["needs"]),
            {
                "item_type": MaterialNeed.ItemType.STANDARD,
                "material": material.pk,
                "department": self.department.pk,
                "area": "Line 9",
                "description": "",
                "unit": "",
                "specification": "Do not lose this specification",
                "quantity": "7",
                "needed_by": "",
                "purpose": "",
            },
        )
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertRegex(html, r'name="item_type"\s+value="standard"\s+checked')
        self.assertNotIn(
            "hidden",
            self._tag_for(html, 'data-need-type-fields="standard"'),
        )
        self.assertIn(
            "hidden",
            self._tag_for(html, 'data-need-type-fields="non_standard"'),
        )
        self.assertNotIn(
            "disabled",
            self._tag_for(html, 'data-need-branch-fields="standard"'),
        )
        self.assertIn(
            "disabled",
            self._tag_for(html, 'data-need-branch-fields="non_standard"'),
        )
        self.assertNotIn("hidden", self._tag_for(html, "data-need-shared-block"))
        self.assertNotIn("disabled", self._tag_for(html, "data-need-shared-fields"))
        self.assertNotIn("hidden", self._tag_for(html, "data-need-footer"))
        self.assertNotIn("disabled", self._tag_for(html, "data-final-submit"))
        self.assertContains(response, 'value="Line 9"')
        self.assertContains(response, 'value="7"')
        self.assertContains(response, "Do not lose this specification")
        self.assertRegex(
            html,
            rf'<option value="{material.pk}"[^>]*selected',
        )

        form_start = html.index("data-operational-form")
        form_end = html.index("</form>", form_start)
        main_form = html[form_start:form_end]
        self.assertEqual(main_form.count('type="submit"'), 1)
        final_start = main_form.index("data-need-footer")
        final_end = main_form.index("</div>", final_start)
        final_actions = main_form[final_start:final_end]
        self.assertEqual(final_actions.count('type="submit"'), 1)
        self.assertEqual(final_actions.count(">Cancel</a>"), 1)
        self.assertEqual(MaterialNeed.objects.count(), 0)

    def test_invalid_non_standard_post_keeps_type_fields_and_one_footer(self):
        self.client.force_login(self.users["enduser"])
        response = self.client.post(
            reverse("form_page", args=["needs"]),
            {
                "item_type": MaterialNeed.ItemType.NON_STANDARD,
                "material": "",
                "department": self.department.pk,
                "area": "Line 11",
                "description": "",
                "unit": "",
                "specification": "",
                "quantity": "2",
                "needed_by": "2026-12-31",
                "purpose": "Repair",
            },
        )
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertRegex(html, r'name="item_type"\s+value="non_standard"\s+checked')
        self.assertIn(
            "hidden",
            self._tag_for(html, 'data-need-type-fields="standard"'),
        )
        self.assertNotIn(
            "hidden",
            self._tag_for(html, 'data-need-type-fields="non_standard"'),
        )
        self.assertIn(
            "disabled",
            self._tag_for(html, 'data-need-branch-fields="standard"'),
        )
        self.assertNotIn(
            "disabled",
            self._tag_for(html, 'data-need-branch-fields="non_standard"'),
        )
        self.assertNotIn("hidden", self._tag_for(html, "data-need-shared-block"))
        self.assertNotIn("disabled", self._tag_for(html, "data-need-shared-fields"))
        self.assertNotIn("hidden", self._tag_for(html, "data-need-footer"))
        self.assertNotIn("disabled", self._tag_for(html, "data-final-submit"))
        self.assertContains(response, "Describe the non-standard material")
        self.assertContains(response, "Enter the unit of measure")
        self.assertContains(response, 'value="Line 11"')
        self.assertEqual(MaterialNeed.objects.count(), 0)

    def test_standard_ignores_inactive_non_standard_values(self):
        material = make_material(code="MAT-INACTIVE", name="Inactive branch bearing")
        self.client.force_login(self.users["enduser"])
        response = self.client.post(
            reverse("form_page", args=["needs"]),
            {
                "item_type": MaterialNeed.ItemType.STANDARD,
                "material": material.pk,
                "department": self.department.pk,
                "area": "Line 10",
                "description": "Inactive branch description",
                "unit": "box",
                "specification": "",
                "quantity": "2",
                "needed_by": "2026-12-31",
                "purpose": "Test inactive branch",
            },
        )
        self.assertEqual(response.status_code, 302)
        need = MaterialNeed.objects.get()
        self.assertEqual(need.item_type, MaterialNeed.ItemType.STANDARD)
        self.assertEqual(need.description, "")
        self.assertEqual(need.unit, material.unit)

    def test_delivery_form_rejects_an_unapproved_purchase_order_id(self):
        supplier = make_supplier()
        need = make_need(self.users["enduser"], self.department, make_material())
        purchase_request = make_pr(
            self.users["pr"], need, status=PurchaseRequest.Status.APPROVED
        )
        quotation = make_quotation(
            self.users["specialist"], purchase_request, supplier, selected=True
        )
        draft_order = make_po(
            self.users["sic"],
            purchase_request,
            quotation,
            status=PurchaseOrder.Status.DRAFT,
        )
        form = operational_forms.DeliveryForm(
            data={
                "purchase_order": draft_order.pk,
                "delivery_date": "2026-11-28",
                "quantity_received": "1",
                "sap_gr_number": "GR-FORGED",
                "remarks": "",
            }
        )
        self.assertFalse(form.is_valid())
        self.assertIn("purchase_order", form.errors)

    def test_system_administrator_page_does_not_load_operational_assets(self):
        self.client.force_login(self.users["sysadmin"])
        response = self.client.get(reverse("system_admin_accounts"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "data-search-combobox")
        self.assertNotContains(response, "operational.js")
        self.assertNotContains(response, "operational.css")
        self.assertNotContains(response, "data-operational-form")


    def test_pr_detail_links_converted_need_for_returned_and_rejected(self):
        self.client.force_login(self.users["pr"])
        for index, status in enumerate(
            (PurchaseRequest.Status.RETURNED, PurchaseRequest.Status.REJECTED),
            start=1,
        ):
            need = make_need(
                self.users["enduser"],
                self.department,
                make_material(code=f"LINK-{index}", name=f"Linked need {index}"),
                status=MaterialNeed.Status.CONVERTED,
                quantity="2",
            )
            purchase_request = make_pr(
                self.users["pr"],
                need,
                status=status,
            )
            need_url = reverse("need_detail", args=["needs", need.reference])
            with self.subTest(status=status):
                response = self.client.get(
                    reverse("need_detail", args=["requests", purchase_request.reference])
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, need.reference)
                self.assertContains(response, need_url)
                self.assertNotContains(response, "Nothing is linked yet.")
                self.assertEqual(self.client.get(need_url).status_code, 200)

                listing = self.client.get(reverse("records", args=["needs"]))
                self.assertNotContains(listing, need.reference)

    def test_pr_linked_need_permission_boundary_shows_reference_only(self):
        need = make_need(
            self.users["enduser"],
            self.department,
            make_material(code="LINK-BOUND", name="Boundary need"),
            status=MaterialNeed.Status.CONVERTED,
            quantity="2",
        )
        purchase_request = make_pr(
            self.users["pr"],
            need,
            status=PurchaseRequest.Status.RETURNED,
        )
        need_url = reverse("need_detail", args=["needs", need.reference])

        self.client.force_login(self.users["sic"])
        response = self.client.get(
            reverse("need_detail", args=["requests", purchase_request.reference])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, need.reference)
        self.assertContains(response, "Reference only")
        self.assertNotContains(response, need_url)
        self.assertEqual(self.client.get(need_url).status_code, 403)

        other_enduser = make_user(
            "other_link_enduser",
            "enduser-maintenance-lead",
            self.department,
        )
        self.client.force_login(other_enduser)
        self.assertEqual(self.client.get(need_url).status_code, 404)

    def test_returned_pr_explains_corrected_new_need_route(self):
        need = make_need(
            self.users["enduser"],
            self.department,
            make_material(code="RETURN-1", name="Returned need"),
            status=MaterialNeed.Status.CONVERTED,
            quantity="2",
        )
        purchase_request = make_pr(
            self.users["pr"],
            need,
            status=PurchaseRequest.Status.RETURNED,
        )
        purchase_request.decision_notes = "Missing specification"
        purchase_request.save(update_fields=["decision_notes"])
        pr_url = reverse(
            "need_detail", args=["requests", purchase_request.reference]
        )

        self.client.force_login(self.users["pr"])
        pr_response = self.client.get(pr_url)
        self.assertContains(pr_response, "corrected new Material Need")
        self.assertContains(pr_response, "replacement PR")
        self.assertContains(pr_response, "replacement PR notes")
        self.assertContains(pr_response, "returned PR")
        self.assertContains(pr_response, "Missing specification")
        self.assertNotContains(pr_response, "Record decision")

        self.client.force_login(self.users["enduser"])
        requester_response = self.client.get(pr_url)
        self.assertContains(requester_response, "Submit a corrected new Material Need")
        self.assertContains(requester_response, "PR Creator")

    def test_records_count_uses_singular_and_plural(self):
        self.client.force_login(self.users["enduser"])

        response = self.client.get(reverse("records", args=["stock"]))
        self.assertContains(response, "0 records")

        make_material(code="COUNT-1", name="Count material one")
        response = self.client.get(reverse("records", args=["stock"]))
        self.assertContains(response, "1 record")
        self.assertNotContains(response, "1 records")

        make_material(code="COUNT-2", name="Count material two")
        response = self.client.get(reverse("records", args=["stock"]))
        self.assertContains(response, "2 records")


    def test_my_requests_linked_need_uses_material_need_route(self):
        material = make_material(code="LIST-LINK", name="List linked material")
        need = make_need(
            self.users["enduser"],
            self.department,
            material,
            status=MaterialNeed.Status.CONVERTED,
            quantity="2",
        )
        purchase_request = make_pr(
            self.users["pr"],
            need,
            status=PurchaseRequest.Status.RETURNED,
        )
        need_url = reverse("need_detail", args=["needs", need.reference])

        self.client.force_login(self.users["pr"])
        response = self.client.get(reverse("records", args=["requests"]))
        self.assertContains(response, need.reference)
        self.assertContains(response, f'href="{need_url}"')
        detail = self.client.get(need_url)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.context["module"]["key"], "needs")

        self.client.force_login(self.users["sic"])
        response = self.client.get(reverse("records", args=["requests"]))
        self.assertContains(response, need.reference)
        self.assertNotContains(response, f'href="{need_url}"')

    def test_corrected_copy_action_is_requester_only_and_returned_only(self):
        material = make_material(code="COPY-GUARD", name="Copy guard material")
        need = make_need(
            self.users["enduser"],
            self.department,
            material,
            status=MaterialNeed.Status.CONVERTED,
            quantity="2",
        )
        returned = make_pr(
            self.users["pr"],
            need,
            status=PurchaseRequest.Status.RETURNED,
        )
        copy_url = reverse("pr_corrected_copy", args=[returned.reference])
        returned_url = reverse("need_detail", args=["requests", returned.reference])

        self.client.force_login(self.users["enduser"])
        response = self.client.get(returned_url)
        self.assertContains(response, "Create corrected copy")
        self.assertContains(response, copy_url)
        self.assertEqual(self.client.get(copy_url).status_code, 200)

        self.client.force_login(self.users["pr"])
        response = self.client.get(returned_url)
        self.assertNotContains(response, "Create corrected copy")
        self.assertEqual(self.client.get(copy_url).status_code, 403)

        self.client.force_login(self.users["sic"])
        response = self.client.get(returned_url)
        self.assertNotContains(response, "Create corrected copy")
        self.assertEqual(self.client.get(copy_url).status_code, 403)

        other_enduser = make_user(
            "other_copy_enduser",
            "enduser-maintenance-lead",
            self.department,
        )
        self.client.force_login(other_enduser)
        self.assertEqual(self.client.get(copy_url).status_code, 404)

        approved_need = make_need(
            self.users["enduser"],
            self.department,
            material,
            status=MaterialNeed.Status.CONVERTED,
            quantity="2",
        )
        approved = make_pr(
            self.users["pr"],
            approved_need,
            status=PurchaseRequest.Status.APPROVED,
        )
        self.client.force_login(self.users["enduser"])
        self.assertEqual(
            self.client.get(
                reverse("pr_corrected_copy", args=[approved.reference])
            ).status_code,
            404,
        )
        self.assertNotContains(
            self.client.get(
                reverse("need_detail", args=["requests", approved.reference])
            ),
            "Create corrected copy",
        )

        rejected_need = make_need(
            self.users["enduser"],
            self.department,
            material,
            status=MaterialNeed.Status.CONVERTED,
            quantity="2",
        )
        rejected = make_pr(
            self.users["pr"],
            rejected_need,
            status=PurchaseRequest.Status.REJECTED,
        )
        self.client.force_login(self.users["enduser"])
        self.assertEqual(
            self.client.get(
                reverse("pr_corrected_copy", args=[rejected.reference])
            ).status_code,
            404,
        )
        self.assertNotContains(
            self.client.get(
                reverse("need_detail", args=["requests", rejected.reference])
            ),
            "Create corrected copy",
        )

    def test_corrected_copy_standard_get_invalid_and_valid_post(self):
        material = make_material(code="COPY-STD", name="Copy standard material")
        source = make_need(
            self.users["enduser"],
            self.department,
            material,
            status=MaterialNeed.Status.CONVERTED,
            quantity="2",
            description="",
        )
        source.area = "Original area"
        source.purpose = "Original purpose"
        source.save(update_fields=["area", "purpose"])
        purchase_request = make_pr(
            self.users["pr"],
            source,
            status=PurchaseRequest.Status.RETURNED,
        )
        purchase_request.decision_notes = "Missing specification"
        purchase_request.save(update_fields=["decision_notes"])
        copy_url = reverse(
            "pr_corrected_copy", args=[purchase_request.reference]
        )

        self.client.force_login(self.users["enduser"])
        response = self.client.get(copy_url)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertContains(response, "This creates a new Material Need")
        self.assertContains(response, "Source returned PR")
        self.assertRegex(html, r'name="item_type"\s+value="standard"\s+checked')
        self.assertRegex(html, rf'<option value="{material.pk}"[^>]*selected')
        self.assertContains(response, 'name="quantity"')
        self.assertContains(response, "Original area")
        self.assertContains(response, "Original purpose")
        self.assertEqual(MaterialNeed.objects.count(), 1)
        self.assertEqual(Material.objects.count(), 1)
        self.assertEqual(PurchaseRequest.objects.count(), 1)

        invalid = {
            "item_type": MaterialNeed.ItemType.STANDARD,
            "material": material.pk,
            "department": self.department.pk,
            "area": "Corrected area",
            "description": "",
            "unit": "",
            "specification": "",
            "quantity": "3",
            "needed_by": "",
            "purpose": "",
        }
        response = self.client.post(copy_url, invalid)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(MaterialNeed.objects.count(), 1)
        self.assertEqual(Material.objects.count(), 1)

        valid = dict(invalid)
        valid.update(
            {
                "needed_by": "2026-12-31",
                "purpose": "Corrected purpose",
            }
        )
        response = self.client.post(copy_url, valid)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(MaterialNeed.objects.count(), 2)
        self.assertEqual(Material.objects.count(), 1)
        self.assertEqual(PurchaseRequest.objects.count(), 1)

        copied = MaterialNeed.objects.exclude(pk=source.pk).get()
        self.assertNotEqual(copied.reference, source.reference)
        self.assertEqual(copied.created_by, self.users["enduser"])
        self.assertEqual(copied.status, MaterialNeed.Status.OPEN)
        self.assertEqual(copied.material, material)

        source.refresh_from_db()
        purchase_request.refresh_from_db()
        self.assertEqual(source.area, "Original area")
        self.assertEqual(source.purpose, "Original purpose")
        self.assertEqual(source.status, MaterialNeed.Status.CONVERTED)
        self.assertEqual(purchase_request.status, PurchaseRequest.Status.RETURNED)
        self.assertEqual(purchase_request.decision_notes, "Missing specification")
        audit = AuditLog.objects.get(
            module="needs",
            record_reference=copied.reference,
            action="Need created",
        )
        self.assertIn(
            f"corrected_from={purchase_request.reference}", audit.details
        )

    def test_corrected_copy_non_standard_creates_new_safe_material(self):
        source_material = Material.objects.create(
            code="NS-COPY-SRC",
            name="Custom gasket",
            unit="pcs",
            is_non_standard=True,
        )
        source = make_need(
            self.users["enduser"],
            self.department,
            source_material,
            status=MaterialNeed.Status.CONVERTED,
            quantity="2",
            item_type=MaterialNeed.ItemType.NON_STANDARD,
            description="Custom gasket",
        )
        purchase_request = make_pr(
            self.users["pr"],
            source,
            status=PurchaseRequest.Status.RETURNED,
        )
        copy_url = reverse(
            "pr_corrected_copy", args=[purchase_request.reference]
        )

        self.client.force_login(self.users["enduser"])
        response = self.client.get(copy_url)
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        self.assertRegex(
            html, r'name="item_type"\s+value="non_standard"\s+checked'
        )
        self.assertContains(response, "Custom gasket")
        self.assertContains(response, 'value="pcs"')
        self.assertEqual(MaterialNeed.objects.count(), 1)
        self.assertEqual(Material.objects.count(), 1)

        response = self.client.post(
            copy_url,
            {
                "item_type": MaterialNeed.ItemType.NON_STANDARD,
                "material": "",
                "department": self.department.pk,
                "area": "Corrected non-standard area",
                "description": "Custom gasket revised",
                "unit": "pcs",
                "specification": "Revised specification",
                "quantity": "3",
                "needed_by": "2026-12-31",
                "purpose": "Corrected non-standard purpose",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(MaterialNeed.objects.count(), 2)
        self.assertEqual(Material.objects.count(), 2)
        copied = MaterialNeed.objects.exclude(pk=source.pk).get()
        self.assertEqual(copied.item_type, MaterialNeed.ItemType.NON_STANDARD)
        self.assertEqual(copied.created_by, self.users["enduser"])
        self.assertEqual(copied.sap_material_code, "")
        self.assertTrue(copied.material.is_non_standard)
        self.assertNotEqual(copied.material, source_material)
        self.assertEqual(copied.material.name, "Custom gasket revised")
        source.refresh_from_db()
        source_material.refresh_from_db()
        self.assertEqual(source.description, "Custom gasket")
        self.assertEqual(source_material.name, "Custom gasket")


class OperationalComboboxAssetTests(TestCase):
    def test_operational_script_implements_search_selection_and_accessibility(self):
        path = finders.find("js/operational.js")
        self.assertTrue(path)
        source = Path(path).read_text(encoding="utf-8")
        for token in [
            'form[data-operational-form] select',
            'setAttribute("role", "combobox")',
            'setAttribute("role", "listbox")',
            'aria-expanded',
            'aria-controls',
            'aria-activedescendant',
            'ArrowDown',
            'Escape',
            'No matches',
            'search-option-secondary',
            'opens-up',
            'data-need-form',
            'data-need-type-fields',
            'data-need-branch-fields',
            'data-need-shared-block',
            'data-need-shared-fields',
            'data-need-footer',
            'data-final-submit',
            'aria-label',
        ]:
            self.assertIn(token, source)

    def test_operational_script_does_not_perform_network_or_programmatic_submit(self):
        path = finders.find("js/operational.js")
        self.assertTrue(path)
        source = Path(path).read_text(encoding="utf-8")
        for forbidden in [
            "fetch(",
            "XMLHttpRequest",
            "requestSubmit",
            "form.submit",
            "window.location",
            "history.pushState",
            "history.replaceState",
        ]:
            self.assertNotIn(forbidden, source)

    def test_operational_styles_include_scroll_and_flip_rules(self):
        path = finders.find("css/operational.css")
        self.assertTrue(path)
        source = Path(path).read_text(encoding="utf-8")
        for token in [
            "max-height",
            "overflow-y: auto",
            "opens-up",
            "[data-need-form] [hidden]",
            "display: none !important",
        ]:
            self.assertIn(token, source)
