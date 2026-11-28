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
from operations.models import MaterialNeed, PurchaseOrder, PurchaseRequest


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
            ("enduser", "needs", "?type=standard", {"material", "department"}),
            ("enduser", "needs", "?type=non_standard", {"description", "unit", "department"}),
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

    def test_material_need_type_selection_has_no_entry_fields(self):
        self.client.force_login(self.users["enduser"])
        response = self.client.get(reverse("form_page", args=["needs"]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Choose the material type first")
        self.assertContains(response, "Standard material")
        self.assertContains(response, "Non-standard material")
        self.assertContains(response, "Continue")
        self.assertNotContains(response, 'name="material"')
        self.assertNotContains(response, 'name="description"')
        self.assertNotContains(response, 'name="unit"')
        self.assertEqual(MaterialNeed.objects.count(), 0)

    def test_each_material_need_wizard_has_its_own_stepper_and_fields(self):
        self.client.force_login(self.users["enduser"])

        standard = self.client.get(
            reverse("form_page", args=["needs"]) + "?type=standard"
        )
        self.assertContains(standard, 'data-wizard-type="standard"')
        self.assertContains(standard, "Select catalog item")
        self.assertContains(standard, "Need details")
        self.assertContains(standard, "Review and submit")
        self.assertContains(standard, "is-current")
        self.assertContains(standard, "step-check")
        self.assertContains(standard, 'aria-current="step"')
        self.assertContains(standard, 'name="material"')
        self.assertNotContains(standard, 'name="description"')
        self.assertNotContains(standard, 'name="unit"')

        non_standard = self.client.get(
            reverse("form_page", args=["needs"]) + "?type=non_standard"
        )
        self.assertContains(non_standard, 'data-wizard-type="non_standard"')
        self.assertContains(non_standard, "Describe material")
        self.assertContains(non_standard, "Need details")
        self.assertContains(non_standard, "Review and submit")
        self.assertContains(non_standard, "is-current")
        self.assertContains(non_standard, "step-check")
        self.assertContains(non_standard, 'name="description"')
        self.assertContains(non_standard, 'name="unit"')
        self.assertNotContains(non_standard, 'name="material"')
        self.assertEqual(MaterialNeed.objects.count(), 0)

    def test_invalid_material_need_post_preserves_values_and_creates_nothing(self):
        material = make_material(code="MAT-PRESERVE", name="Preserved bearing")
        self.client.force_login(self.users["enduser"])
        response = self.client.post(
            reverse("form_page", args=["needs"]) + "?type=standard",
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
        self.assertContains(response, 'value="Line 9"')
        self.assertContains(response, 'value="7"')
        self.assertContains(response, "Do not lose this specification")
        html = response.content.decode()
        self.assertRegex(
            html,
            rf'<option value="{material.pk}"[^>]*selected',
        )
        self.assertEqual(MaterialNeed.objects.count(), 0)

    def test_standard_wizard_ignores_inactive_non_standard_values(self):
        material = make_material(code="MAT-INACTIVE", name="Inactive branch bearing")
        self.client.force_login(self.users["enduser"])
        response = self.client.post(
            reverse("form_page", args=["needs"]) + "?type=standard",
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
            'data-form-steps',
            'data-next-step',
            'data-prev-step',
            'data-confirm-discard',
            'is-complete',
            'is-current',
            'aria-label',
        ]:
            self.assertIn(token, source)

    def test_operational_styles_include_scroll_and_flip_rules(self):
        path = finders.find("css/operational.css")
        self.assertTrue(path)
        source = Path(path).read_text(encoding="utf-8")
        for token in [
            "max-height",
            "overflow-y: auto",
            "opens-up",
            ".form-progress",
            ".form-step",
            ".review-list",
            ".step-check",
            ".wizard-head",
            ".wizard-badge",
        ]:
            self.assertIn(token, source)
