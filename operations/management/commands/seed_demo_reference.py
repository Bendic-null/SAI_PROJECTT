from datetime import timedelta
from decimal import Decimal
import os

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import ProtectedError, Q
from django.utils import timezone

from accounts.models import Department, UserProfile
from operations import services
from operations.models import (
    AuditLog,
    Delivery,
    Invoice,
    IssueSlip,
    Material,
    MaterialNeed,
    PurchaseOrder,
    PurchaseRequest,
    Quotation,
    StockMovement,
    Supplier,
)


SEED_VERSION = "2"
WORKFLOW_MARKER = "DEMO-SEED-V2"
WORKFLOW_ROLES = {
    "enduser": "enduser-maintenance-lead",
    "pr_creator": "pr-creator",
    "odm": "odm",
    "specialist": "procurement-specialist",
    "site_lead": "procurement-site-lead",
    "strategic_lead": "procurement-strategic-lead",
    "sic": "sic-stockroom-gr-creator",
    "dct": "dct",
    "accounting": "accounting-finance",
}
WORKFLOW_SPECS = [
    (1, "DEMO-MAINT", "DEMO-MAT-001", "DEMO-SUP-001"),
    (2, "DEMO-PROD", "DEMO-MAT-002", "DEMO-SUP-002"),
    (3, "DEMO-UTIL", "DEMO-MAT-005", "DEMO-SUP-003"),
    (4, "DEMO-FAC", "DEMO-MAT-007", "DEMO-SUP-004"),
    (5, "DEMO-QA", "DEMO-MAT-010", "DEMO-SUP-005"),
]
WORKFLOW_NEED_MARKERS = [
    f"{WORKFLOW_MARKER}-NEED-{index:03d}" for index, *_rest in WORKFLOW_SPECS
]

CURRENT_DEPARTMENTS = [
    ("DEMO-MAINT", "DEMO - Maintenance"),
    ("DEMO-PROD", "DEMO - Production"),
    ("DEMO-UTIL", "DEMO - Utilities"),
    ("DEMO-FAC", "DEMO - Facilities"),
    ("DEMO-QA", "DEMO - Quality Assurance"),
    ("DEMO-WARE", "DEMO - Warehouse"),
]

CURRENT_MATERIALS = [
    ("DEMO-MAT-001", "DEMO - Bearing 6204-2RS", "pcs", "8"),
    ("DEMO-MAT-002", "DEMO - Hydraulic hose 1/2 in", "m", "5"),
    ("DEMO-MAT-003", "DEMO - Safety gloves", "pair", "10"),
    ("DEMO-MAT-004", "DEMO - Electrical tape", "roll", "10"),
    ("DEMO-MAT-005", "DEMO - Gear oil ISO 68", "L", "6"),
    ("DEMO-MAT-006", "DEMO - Stainless bolt M8 x 40", "pcs", "20"),
    ("DEMO-MAT-007", "DEMO - Air filter cartridge", "pcs", "4"),
    ("DEMO-MAT-008", "DEMO - V-belt A-42", "pcs", "5"),
    ("DEMO-MAT-009", "DEMO - Grease cartridge EP2", "cartridge", "6"),
    ("DEMO-MAT-010", "DEMO - LED panel lamp 40W", "pcs", "5"),
]

CURRENT_SUPPLIERS = [
    ("DEMO-SUP-001", "DEMO - Northline Industrial Supply"),
    ("DEMO-SUP-002", "DEMO - Harbor Tools & Parts"),
    ("DEMO-SUP-003", "DEMO - Summit Electrical Trading"),
    ("DEMO-SUP-004", "DEMO - Meridian Maintenance Products"),
    ("DEMO-SUP-005", "DEMO - Beacon Lighting & Controls"),
]

LEGACY_DEPARTMENTS = [
    ("DEMO-MAINT", "DEMO - Maintenance"),
    ("DEMO-ELEC", "DEMO - Electrical"),
    ("DEMO-MECH", "DEMO - Mechanical"),
    ("DEMO-WARE", "DEMO - Warehouse"),
    ("DEMO-PROC", "DEMO - Procurement"),
    ("DEMO-ADMIN", "DEMO - Administration"),
]

LEGACY_MATERIALS = [
    ("DEMO-MAT-001", "DEMO - Bearing 6204"),
    ("DEMO-MAT-002", "DEMO - Hydraulic Hose 1/2 in"),
    ("DEMO-MAT-003", "DEMO - Safety Gloves"),
    ("DEMO-MAT-004", "DEMO - Electrical Tape"),
    ("DEMO-MAT-005", "DEMO - Gear Oil ISO 68"),
    ("DEMO-MAT-006", "DEMO - Stainless Bolt M8"),
]

LEGACY_SUPPLIERS = [
    ("DEMO-SUP-001", "DEMO - Northline Industrial Supply"),
    ("DEMO-SUP-002", "DEMO - Harbor Tools & Parts"),
    ("DEMO-SUP-003", "DEMO - Summit Electrical Trading"),
]


class Command(BaseCommand):
    help = (
        "Plan or apply the fictional DEMO- reference set. Dry run by default. "
        "Use --apply to seed and --replace to remove exact, unreferenced legacy "
        "DEMO- rows before seeding."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply",
            action="store_true",
            help="Write the demo data. Without this flag the command is a dry run.",
        )
        parser.add_argument(
            "--replace",
            action="store_true",
            help=(
                "With --apply, remove exact legacy DEMO- reference rows that are "
                "unreferenced before seeding. Without --apply this only appears in the plan."
            ),
        )
        parser.add_argument(
            "--with-workflow",
            action="store_true",
            help=(
                "Also plan/seed five linked demo workflow chains through the existing "
                "authorized services. Requires all nine --actor options."
            ),
        )
        parser.add_argument(
            "--actor",
            action="append",
            default=[],
            metavar="ROLE=USERNAME",
            help=(
                "Existing demo/test account for a workflow role. Required roles: "
                + ", ".join(WORKFLOW_ROLES)
            ),
        )
        parser.add_argument(
            "--confirm-demo-actors",
            action="store_true",
            help="Confirm the supplied users are safe non-admin demo/test actors.",
        )

    def handle(self, *args, **options):
        target = self._target()
        self.stdout.write(
            "Target: engine=%s database=%s host=%s"
            % (target["engine"], target["database"], target["host_class"])
        )
        self.stdout.write(
            "Seed marker: exact DEMO- code/name pairs, version %s; legacy v1 rows are recognised."
            % SEED_VERSION
        )

        self._assert_read_target(target)

        if options["apply"]:
            self._assert_write_environment(target)

        actors = None
        if options["with_workflow"]:
            actors = self._resolve_actors(options["actor"])
            if options["apply"] and not options["confirm_demo_actors"]:
                raise CommandError(
                    "Refusing to apply workflow data: pass --confirm-demo-actors "
                    "to confirm the supplied users are safe demo/test actors."
                )

        plan = self._build_plan()
        self._print_plan(plan, options)
        if options["with_workflow"]:
            self._print_workflow_plan(actors)

        if not options["apply"]:
            self.stdout.write("DRY RUN: no rows were removed or created.")
            return

        with transaction.atomic():
            if options["replace"]:
                removed = self._remove_safe(plan["remove_candidates"])
            else:
                removed = {"departments": 0, "materials": 0, "suppliers": 0}

            seeded = self._seed_current()
            workflow = (
                self._seed_workflow(actors) if options["with_workflow"] else None
            )

        self.stdout.write(
            "Removed departments=%d materials=%d suppliers=%d."
            % (
                removed["departments"],
                removed["materials"],
                removed["suppliers"],
            )
        )
        self.stdout.write(
            "Created departments=%d materials=%d suppliers=%d."
            % (
                seeded["created"]["departments"],
                seeded["created"]["materials"],
                seeded["created"]["suppliers"],
            )
        )
        if workflow:
            self.stdout.write(
                "Workflow created needs=%d requests=%d quotations=%d orders=%d "
                "deliveries=%d issues=%d invoices=%d."
                % (
                    workflow["created"]["needs"],
                    workflow["created"]["requests"],
                    workflow["created"]["quotations"],
                    workflow["created"]["orders"],
                    workflow["created"]["deliveries"],
                    workflow["created"]["issues"],
                    workflow["created"]["invoices"],
                )
            )
        if not options["replace"]:
            self.stdout.write(
                "Cleanup not requested; legacy DEMO- rows were left untouched."
            )
        if seeded["conflicts"]:
            self.stdout.write(
                "Conflicts preserved (codes exist with different names): %d."
                % len(seeded["conflicts"])
            )
        if options["with_workflow"]:
            self.stdout.write(
                "Audit entries were created only by the existing service actions."
            )
            self.stdout.write(
                "No users, groups, roles, permissions, or System Administrator records were changed."
            )
        else:
            self.stdout.write(
                "No users, groups, roles, permissions, or audit records were changed."
            )

    def _target(self):
        database = connection.settings_dict.get("NAME") or ""
        host = connection.settings_dict.get("HOST") or ""
        host_lower = host.lower()
        if connection.vendor == "sqlite":
            host_class = "local-sqlite"
        elif "supabase" in host_lower:
            host_class = "supabase-hosted"
        elif host_lower in {"localhost", "127.0.0.1", "::1"}:
            host_class = "local"
        else:
            host_class = "remote"
        return {
            "engine": connection.vendor,
            "database": database,
            "host_lower": host_lower,
            "host_class": host_class,
        }

    def _assert_read_target(self, target):
        if target["host_class"] != "supabase-hosted":
            return
        confirmation = (os.environ.get("SIA_DEMO_SEED_CONFIRM_DATABASE") or "").strip()
        allowed = (os.environ.get("SIA_DEMO_SEED_ALLOW_SUPABASE") or "").strip()
        if allowed != "1" or confirmation != str(target["database"]):
            raise CommandError(
                "Refusing to read a Supabase-hosted target without explicit "
                "SIA_DEMO_SEED_ALLOW_SUPABASE=1 and the exact "
                "SIA_DEMO_SEED_CONFIRM_DATABASE value."
            )

    def _assert_write_environment(self, target):
        environment = (os.environ.get("SIA_ENV") or "").strip().lower()
        enabled = (os.environ.get("SIA_DEMO_SEED_ENABLED") or "").strip() == "1"

        if environment not in {"development", "dev", "test"}:
            raise CommandError(
                "Refusing to write: set SIA_ENV=development|dev|test explicitly."
            )
        if not enabled:
            raise CommandError(
                "Refusing to write: set SIA_DEMO_SEED_ENABLED=1 explicitly."
            )
        if not settings.DEBUG and environment != "test":
            raise CommandError(
                "Refusing to write: the target does not look like a development/test environment."
            )

        if target["engine"] != "sqlite":
            confirmation = (os.environ.get("SIA_DEMO_SEED_CONFIRM_DATABASE") or "").strip()
            if not confirmation or confirmation != str(target["database"]):
                raise CommandError(
                    "Refusing to write: set SIA_DEMO_SEED_CONFIRM_DATABASE to the exact database name."
                )
            if target["host_class"] == "supabase-hosted":
                allowed = (os.environ.get("SIA_DEMO_SEED_ALLOW_SUPABASE") or "").strip()
                if allowed != "1":
                    raise CommandError(
                        "Refusing to write: Supabase-hosted targets require "
                        "SIA_DEMO_SEED_ALLOW_SUPABASE=1 and an explicitly confirmed database."
                    )

    def _resolve_actors(self, actor_specs):
        if not actor_specs:
            raise CommandError(
                "Workflow seeding requires --actor role=username for every workflow role."
            )

        parsed = {}
        for spec in actor_specs:
            if "=" not in spec:
                raise CommandError(
                    "Invalid --actor value. Use role=username with an existing demo/test account."
                )
            role, username = spec.split("=", 1)
            role = role.strip()
            username = username.strip()
            if role not in WORKFLOW_ROLES:
                raise CommandError(
                    "Unknown workflow actor role. Allowed roles: %s."
                    % ", ".join(WORKFLOW_ROLES)
                )
            if not username:
                raise CommandError("Actor username cannot be blank.")
            parsed[role] = username

        missing = [role for role in WORKFLOW_ROLES if role not in parsed]
        if missing:
            raise CommandError(
                "Missing workflow actors for: %s." % ", ".join(missing)
            )

        User = get_user_model()
        actors = {}
        for role, group_name in WORKFLOW_ROLES.items():
            user = User.objects.filter(username=parsed[role]).first()
            if user is None:
                raise CommandError(
                    "Actor for role %s does not exist; no users are created by this command."
                    % role
                )
            if user.groups.filter(name="system-administrator").exists():
                raise CommandError(
                    "Actor for role %s is a System Administrator; choose a non-admin demo actor."
                    % role
                )
            if not user.groups.filter(name=group_name).exists():
                raise CommandError(
                    "Actor for role %s does not have the required %s group."
                    % (role, group_name)
                )
            actors[role] = user

        self.stdout.write(
            "Actors validated for all nine workflow roles; no users or groups were changed."
        )
        return actors

    def _workflow_existing_counts(self):
        needs = MaterialNeed.objects.filter(purpose__in=WORKFLOW_NEED_MARKERS).count()
        requests = PurchaseRequest.objects.filter(
            material_need__purpose__in=WORKFLOW_NEED_MARKERS
        ).count()
        quotations = Quotation.objects.filter(
            purchase_request__material_need__purpose__in=WORKFLOW_NEED_MARKERS,
            notes=WORKFLOW_MARKER,
        ).count()
        orders = PurchaseOrder.objects.filter(
            purchase_request__material_need__purpose__in=WORKFLOW_NEED_MARKERS
        ).count()
        deliveries = Delivery.objects.filter(remarks=WORKFLOW_MARKER).count()
        issues = IssueSlip.objects.filter(
            material_need__purpose__in=WORKFLOW_NEED_MARKERS
        ).count()
        invoices = Invoice.objects.filter(
            invoice_number__startswith=f"{WORKFLOW_MARKER}-INV-"
        ).count()
        return {
            "needs": needs,
            "requests": requests,
            "quotations": quotations,
            "orders": orders,
            "deliveries": deliveries,
            "issues": issues,
            "invoices": invoices,
        }

    def _print_workflow_plan(self, actors):
        counts = self._workflow_existing_counts()
        target = len(WORKFLOW_SPECS)
        self.stdout.write(
            "Workflow target: needs=%d requests=%d quotations=%d orders=%d "
            "deliveries=%d issues=%d invoices=%d."
            % (target, target, target, target, target, target, target)
        )
        self.stdout.write(
            "Existing DEMO-SEED-V2 workflow rows: needs=%d requests=%d quotations=%d "
            "orders=%d deliveries=%d issues=%d invoices=%d."
            % (
                counts["needs"],
                counts["requests"],
                counts["quotations"],
                counts["orders"],
                counts["deliveries"],
                counts["issues"],
                counts["invoices"],
            )
        )
        self.stdout.write(
            "Workflow plan: create or advance only the marked demo chains through services; "
            "no direct audit or stock inserts."
        )

    def _seed_workflow(self, actors):
        departments = {
            code: Department.objects.filter(code=code, name=name).first()
            for code, name in CURRENT_DEPARTMENTS
        }
        materials = {
            code: Material.objects.filter(code=code, name=name).first()
            for code, name, _unit, _reorder in CURRENT_MATERIALS
        }
        suppliers = {
            code: Supplier.objects.filter(code=code, name=name).first()
            for code, name in CURRENT_SUPPLIERS
        }

        if any(row is None for row in departments.values()):
            raise CommandError("Run the reference seed first; a demo department is missing.")
        if any(row is None for row in materials.values()):
            raise CommandError("Run the reference seed first; a demo material is missing.")
        if any(row is None for row in suppliers.values()):
            raise CommandError("Run the reference seed first; a demo supplier is missing.")

        today = timezone.localdate()
        created = {
            "needs": 0,
            "requests": 0,
            "quotations": 0,
            "orders": 0,
            "deliveries": 0,
            "issues": 0,
            "invoices": 0,
        }

        for index, department_code, material_code, supplier_code in WORKFLOW_SPECS:
            marker = f"{WORKFLOW_MARKER}-NEED-{index:03d}"
            need = MaterialNeed.objects.filter(purpose=marker).first()
            if need is None:
                need = services.create_material_need(
                    actors["enduser"],
                    department=departments[department_code],
                    material=materials[material_code],
                    quantity="10",
                    area="DEMO - Seed area",
                    description=f"DEMO - Seed need {index:03d}",
                    specification="DEMO - Seed specification",
                    needed_by=today + timedelta(days=30),
                    purpose=marker,
                )
                created["needs"] += 1

            purchase_request = PurchaseRequest.objects.filter(
                material_need=need
            ).first()
            if purchase_request is None:
                purchase_request = services.create_purchase_request(
                    actors["pr_creator"],
                    material_need=need,
                    sap_pr_number="",
                    notes=marker,
                )
                created["requests"] += 1

            if purchase_request.status == PurchaseRequest.Status.PENDING_ODM:
                services.decide_purchase_request(
                    actors["odm"],
                    purchase_request=purchase_request,
                    decision=PurchaseRequest.Status.APPROVED,
                    notes=marker,
                )
                purchase_request.refresh_from_db()
            elif purchase_request.status != PurchaseRequest.Status.APPROVED:
                raise CommandError(
                    "Existing demo purchase request %s is not approved and cannot be advanced."
                    % purchase_request.reference
                )

            quotation = Quotation.objects.filter(
                purchase_request=purchase_request,
                notes=WORKFLOW_MARKER,
            ).first()
            if quotation is None:
                amount = Decimal(100 + index * 10)
                quotation = services.create_quotation(
                    actors["specialist"],
                    purchase_request=purchase_request,
                    supplier=suppliers[supplier_code],
                    unit_price=amount,
                    total_amount=amount,
                    notes=WORKFLOW_MARKER,
                )
                created["quotations"] += 1

            purchase_order = PurchaseOrder.objects.filter(
                purchase_request=purchase_request
            ).first()
            if purchase_order is None:
                if not quotation.is_selected:
                    services.select_quotation(
                        actors["specialist"],
                        quotation=quotation,
                        notes=WORKFLOW_MARKER,
                    )
                    quotation.refresh_from_db()
                purchase_order = services.create_purchase_order(
                    actors["specialist"],
                    purchase_request=purchase_request,
                    quotation=quotation,
                    sap_po_number="",
                    total_amount=quotation.total_amount,
                )
                created["orders"] += 1

            if purchase_order.quotation_id != quotation.id:
                raise CommandError(
                    "Existing demo purchase order %s uses a different quotation; preserved."
                    % purchase_order.reference
                )

            if purchase_order.status == PurchaseOrder.Status.SITE_REVIEW:
                services.review_purchase_order(
                    actors["site_lead"],
                    purchase_order=purchase_order,
                    decision="endorse",
                    notes=WORKFLOW_MARKER,
                )
                purchase_order.refresh_from_db()
            if purchase_order.status == PurchaseOrder.Status.STRATEGIC_APPROVAL:
                services.approve_purchase_order(
                    actors["strategic_lead"],
                    purchase_order=purchase_order,
                    decision=PurchaseOrder.Status.APPROVED,
                    notes=WORKFLOW_MARKER,
                )
                purchase_order.refresh_from_db()
            if purchase_order.status not in {
                PurchaseOrder.Status.APPROVED,
                PurchaseOrder.Status.PARTIALLY_DELIVERED,
                PurchaseOrder.Status.DELIVERED,
            }:
                raise CommandError(
                    "Existing demo purchase order %s is not approved and cannot be advanced."
                    % purchase_order.reference
                )

            delivery = Delivery.objects.filter(
                purchase_order=purchase_order,
                remarks=WORKFLOW_MARKER,
            ).first()
            if delivery is None:
                delivery = services.record_delivery(
                    actors["sic"],
                    purchase_order=purchase_order,
                    quantity_received="5",
                    delivery_date=today,
                    gr_reference=f"{WORKFLOW_MARKER}-GR-{index:03d}",
                    remarks=WORKFLOW_MARKER,
                )
                created["deliveries"] += 1
                purchase_order.refresh_from_db()

            issue = IssueSlip.objects.filter(material_need=need).first()
            if issue is None:
                services.record_issue(
                    actors["sic"],
                    material=need.material,
                    quantity="1",
                    material_need=need,
                )
                created["issues"] += 1

            invoice_number = f"{WORKFLOW_MARKER}-INV-{index:03d}"
            invoice = Invoice.objects.filter(invoice_number=invoice_number).first()
            if invoice is None:
                invoice = services.log_invoice(
                    actors["dct"],
                    purchase_order=purchase_order,
                    delivery=delivery,
                    invoice_number=invoice_number,
                    amount=quotation.total_amount,
                    remarks=WORKFLOW_MARKER,
                )
                created["invoices"] += 1

            if invoice.status == Invoice.Status.LOGGED:
                services.handoff_invoice(actors["dct"], invoice=invoice)
                invoice.refresh_from_db()
            if invoice.status == Invoice.Status.HANDED_OFF:
                services.review_invoice(
                    actors["accounting"],
                    invoice=invoice,
                    outcome=Invoice.Status.MATCHED,
                )
                invoice.refresh_from_db()
            if invoice.status != Invoice.Status.MATCHED:
                raise CommandError(
                    "Existing demo invoice %s is not matched; preserved."
                    % invoice.reference
                )

        return {"created": created}

    def _build_plan(self):
        current = {
            "departments": self._find_exact(Department, CURRENT_DEPARTMENTS),
            "materials": self._find_exact(
                Material, [(code, name) for code, name, _unit, _reorder in CURRENT_MATERIALS]
            ),
            "suppliers": self._find_exact(Supplier, CURRENT_SUPPLIERS),
        }
        legacy = {
            "departments": self._find_exact(Department, LEGACY_DEPARTMENTS),
            "materials": self._find_exact(Material, LEGACY_MATERIALS),
            "suppliers": self._find_exact(Supplier, LEGACY_SUPPLIERS),
        }

        current_pairs = {
            "departments": set(CURRENT_DEPARTMENTS),
            "materials": {(code, name) for code, name, _unit, _reorder in CURRENT_MATERIALS},
            "suppliers": set(CURRENT_SUPPLIERS),
        }

        legacy_only = {
            "departments": [
                row
                for row in legacy["departments"]
                if (row.code, row.name) not in current_pairs["departments"]
            ],
            "materials": [
                row
                for row in legacy["materials"]
                if (row.code, row.name) not in current_pairs["materials"]
            ],
            "suppliers": [
                row
                for row in legacy["suppliers"]
                if (row.code, row.name) not in current_pairs["suppliers"]
            ],
        }

        remove_candidates = {
            "departments": [row for row in legacy_only["departments"] if not self._referenced(row)],
            "materials": [row for row in legacy_only["materials"] if not self._referenced(row)],
            "suppliers": [row for row in legacy_only["suppliers"] if not self._referenced(row)],
        }
        referenced = {
            key: [row for row in legacy_only[key] if self._referenced(row)]
            for key in legacy_only
        }

        conflicts = self._conflicts()
        missing = self._missing_current()

        return {
            "current": current,
            "legacy_only": legacy_only,
            "remove_candidates": remove_candidates,
            "referenced": referenced,
            "conflicts": conflicts,
            "missing": missing,
        }

    def _find_exact(self, model, pairs):
        query = Q()
        for code, name in pairs:
            query |= Q(code=code, name=name)
        if not query:
            return []
        return list(model.objects.filter(query))

    def _referenced(self, row):
        if isinstance(row, Department):
            return (
                MaterialNeed.objects.filter(department=row).exists()
                or UserProfile.objects.filter(department=row).exists()
            )
        if isinstance(row, Material):
            return (
                MaterialNeed.objects.filter(material=row).exists()
                or StockMovement.objects.filter(material=row).exists()
                or IssueSlip.objects.filter(material=row).exists()
            )
        if isinstance(row, Supplier):
            return (
                Quotation.objects.filter(supplier=row).exists()
                or PurchaseOrder.objects.filter(supplier=row).exists()
            )
        return True

    def _conflicts(self):
        conflicts = []
        checks = [
            (Department, [(code, name) for code, name in CURRENT_DEPARTMENTS + LEGACY_DEPARTMENTS]),
            (
                Material,
                [
                    (code, name)
                    for code, name, _unit, _reorder in CURRENT_MATERIALS
                ]
                + list(LEGACY_MATERIALS),
            ),
            (Supplier, [(code, name) for code, name in CURRENT_SUPPLIERS + LEGACY_SUPPLIERS]),
        ]
        for model, pairs in checks:
            seen = set()
            for code, name in pairs:
                if (code, name) in seen:
                    continue
                seen.add((code, name))
                existing = model.objects.filter(code=code).exclude(name=name).first()
                if existing:
                    conflicts.append(existing)
        return conflicts

    def _missing_current(self):
        missing = {"departments": [], "materials": [], "suppliers": []}
        for code, name in CURRENT_DEPARTMENTS:
            if not Department.objects.filter(code=code).exists():
                missing["departments"].append((code, name))
        for code, name, _unit, _reorder in CURRENT_MATERIALS:
            if not Material.objects.filter(code=code).exists():
                missing["materials"].append((code, name))
        for code, name in CURRENT_SUPPLIERS:
            if not Supplier.objects.filter(code=code).exists():
                missing["suppliers"].append((code, name))
        return missing

    def _print_plan(self, plan, options):
        current = plan["current"]
        legacy = plan["legacy_only"]
        remove = plan["remove_candidates"]
        referenced = plan["referenced"]
        missing = plan["missing"]

        self.stdout.write(
            "Existing current-set rows: departments=%d materials=%d suppliers=%d."
            % (
                len(current["departments"]),
                len(current["materials"]),
                len(current["suppliers"]),
            )
        )
        self.stdout.write(
            "Existing legacy-only DEMO- rows: departments=%d materials=%d suppliers=%d."
            % (
                len(legacy["departments"]),
                len(legacy["materials"]),
                len(legacy["suppliers"]),
            )
        )
        self.stdout.write(
            "Remove candidates (exact DEMO- rows, unreferenced): departments=%d materials=%d suppliers=%d."
            % (
                len(remove["departments"]),
                len(remove["materials"]),
                len(remove["suppliers"]),
            )
        )
        self.stdout.write(
            "Kept because referenced or protected: departments=%d materials=%d suppliers=%d."
            % (
                len(referenced["departments"]),
                len(referenced["materials"]),
                len(referenced["suppliers"]),
            )
        )
        self.stdout.write(
            "Create candidates: departments=%d materials=%d suppliers=%d."
            % (
                len(missing["departments"]),
                len(missing["materials"]),
                len(missing["suppliers"]),
            )
        )
        if plan["conflicts"]:
            self.stdout.write(
                "Code conflicts preserved (not modified): %d." % len(plan["conflicts"])
            )
        if options["replace"]:
            self.stdout.write(
                "Plan: remove unreferenced exact legacy rows, then seed missing current rows."
            )
        elif options["apply"]:
            self.stdout.write(
                "Plan: seed missing current rows only. Pass --replace to remove legacy rows."
            )
        else:
            self.stdout.write(
                "Plan: dry run only. Pass --apply to seed; add --replace to remove legacy rows."
            )

    def _remove_safe(self, candidates):
        removed = {"departments": 0, "materials": 0, "suppliers": 0}
        for row in candidates["departments"]:
            try:
                row.delete()
                removed["departments"] += 1
            except ProtectedError:
                pass
        for row in candidates["materials"]:
            try:
                row.delete()
                removed["materials"] += 1
            except ProtectedError:
                pass
        for row in candidates["suppliers"]:
            try:
                row.delete()
                removed["suppliers"] += 1
            except ProtectedError:
                pass
        return removed

    def _seed_current(self):
        created = {"departments": 0, "materials": 0, "suppliers": 0}
        skipped = {"departments": 0, "materials": 0, "suppliers": 0}
        conflicts = []

        for code, name in CURRENT_DEPARTMENTS:
            existing = Department.objects.filter(code=code).first()
            if existing:
                if existing.name == name:
                    skipped["departments"] += 1
                else:
                    conflicts.append(existing)
                continue
            Department.objects.create(code=code, name=name)
            created["departments"] += 1

        for code, name, unit, reorder in CURRENT_MATERIALS:
            existing = Material.objects.filter(code=code).first()
            if existing:
                if existing.name == name:
                    skipped["materials"] += 1
                else:
                    conflicts.append(existing)
                continue
            Material.objects.create(
                code=code,
                name=name,
                unit=unit,
                reorder_level=Decimal(reorder),
                is_non_standard=False,
            )
            created["materials"] += 1

        for code, name in CURRENT_SUPPLIERS:
            existing = Supplier.objects.filter(code=code).first()
            if existing:
                if existing.name == name:
                    skipped["suppliers"] += 1
                else:
                    conflicts.append(existing)
                continue
            Supplier.objects.create(code=code, name=name)
            created["suppliers"] += 1

        return {"created": created, "skipped": skipped, "conflicts": conflicts}
