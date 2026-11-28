from decimal import Decimal
import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import ProtectedError, Q

from accounts.models import Department, UserProfile
from operations.models import (
    IssueSlip,
    Material,
    MaterialNeed,
    PurchaseOrder,
    Quotation,
    StockMovement,
    Supplier,
)


SEED_VERSION = "2"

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
            help="Write the demo reference data. Without this flag the command is a dry run.",
        )
        parser.add_argument(
            "--replace",
            action="store_true",
            help=(
                "With --apply, remove exact legacy DEMO- reference rows that are "
                "unreferenced before seeding. Without --apply this only appears in the plan."
            ),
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

        plan = self._build_plan()
        self._print_plan(plan, options)

        if not options["apply"]:
            self.stdout.write("DRY RUN: no rows were removed or created.")
            return

        with transaction.atomic():
            if options["replace"]:
                removed = self._remove_safe(plan["remove_candidates"])
            else:
                removed = {"departments": 0, "materials": 0, "suppliers": 0}

            seeded = self._seed_current()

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
        if not options["replace"]:
            self.stdout.write(
                "Cleanup not requested; legacy DEMO- rows were left untouched."
            )
        if seeded["conflicts"]:
            self.stdout.write(
                "Conflicts preserved (codes exist with different names): %d."
                % len(seeded["conflicts"])
            )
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
