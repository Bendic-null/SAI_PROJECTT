from io import StringIO
import os
from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from accounts.models import Department
from operations._test_helpers import make_material, make_need, make_user
from operations.management.commands.seed_demo_reference import (
    CURRENT_DEPARTMENTS,
    CURRENT_MATERIALS,
    CURRENT_SUPPLIERS,
    LEGACY_DEPARTMENTS,
    Command,
)
from operations.models import (
    AuditLog,
    Material,
    MaterialNeed,
    StockMovement,
    Supplier,
)


class DemoSeedCommandTests(TestCase):
    def _run(self, *args):
        output = StringIO()
        call_command("seed_demo_reference", *args, stdout=output)
        return output.getvalue()

    def _apply_env(self):
        return patch.dict(
            os.environ,
            {"SIA_ENV": "test", "SIA_DEMO_SEED_ENABLED": "1"},
            clear=False,
        )

    def test_dry_run_is_default_and_writes_nothing(self):
        output = self._run()
        self.assertIn("DRY RUN", output)
        self.assertIn("no rows were removed or created", output)
        self.assertIn(
            "Create candidates: departments=%d materials=%d suppliers=%d."
            % (len(CURRENT_DEPARTMENTS), len(CURRENT_MATERIALS), len(CURRENT_SUPPLIERS)),
            output,
        )
        self.assertEqual(Department.objects.count(), 0)
        self.assertEqual(Material.objects.count(), 0)
        self.assertEqual(Supplier.objects.count(), 0)

    def test_apply_requires_explicit_environment_and_enablement(self):
        with patch.dict(
            os.environ,
            {"SIA_ENV": "test", "SIA_DEMO_SEED_ENABLED": "0"},
            clear=False,
        ):
            with self.assertRaises(CommandError):
                self._run("--apply")
        self.assertEqual(Department.objects.count(), 0)

        with patch.dict(
            os.environ,
            {"SIA_ENV": "production", "SIA_DEMO_SEED_ENABLED": "1"},
            clear=False,
        ):
            with self.assertRaises(CommandError):
                self._run("--apply")
        self.assertEqual(Department.objects.count(), 0)

    def test_supabase_target_requires_explicit_read_and_write_confirmation(self):
        command = Command()
        target = {
            "engine": "postgresql",
            "database": "demo_db",
            "host_lower": "db.example.supabase.co",
            "host_class": "supabase-hosted",
        }

        with patch.dict(
            os.environ,
            {"SIA_DEMO_SEED_ALLOW_SUPABASE": "", "SIA_DEMO_SEED_CONFIRM_DATABASE": ""},
            clear=False,
        ):
            with self.assertRaises(CommandError):
                command._assert_read_target(target)

        with patch.dict(
            os.environ,
            {
                "SIA_DEMO_SEED_ALLOW_SUPABASE": "1",
                "SIA_DEMO_SEED_CONFIRM_DATABASE": "demo_db",
            },
            clear=False,
        ):
            command._assert_read_target(target)

        with patch.dict(
            os.environ,
            {
                "SIA_ENV": "test",
                "SIA_DEMO_SEED_ENABLED": "1",
                "SIA_DEMO_SEED_ALLOW_SUPABASE": "1",
                "SIA_DEMO_SEED_CONFIRM_DATABASE": "demo_db",
            },
            clear=False,
        ):
            command._assert_write_environment(target)

        with patch.dict(
            os.environ,
            {
                "SIA_ENV": "test",
                "SIA_DEMO_SEED_ENABLED": "1",
                "SIA_DEMO_SEED_ALLOW_SUPABASE": "0",
                "SIA_DEMO_SEED_CONFIRM_DATABASE": "demo_db",
            },
            clear=False,
        ):
            with self.assertRaises(CommandError):
                command._assert_write_environment(target)

    def test_apply_is_idempotent_and_does_not_touch_admin_or_audit_data(self):
        users_before = get_user_model().objects.count()
        groups_before = Group.objects.count()
        audit_before = AuditLog.objects.count()

        with self._apply_env():
            first = self._run("--apply")
            second = self._run("--apply")

        self.assertIn(
            "Created departments=%d materials=%d suppliers=%d."
            % (len(CURRENT_DEPARTMENTS), len(CURRENT_MATERIALS), len(CURRENT_SUPPLIERS)),
            first,
        )
        self.assertIn("Created departments=0 materials=0 suppliers=0.", second)
        self.assertEqual(
            Department.objects.filter(code__in=[code for code, _name in CURRENT_DEPARTMENTS]).count(),
            len(CURRENT_DEPARTMENTS),
        )
        self.assertEqual(
            Material.objects.filter(code__in=[code for code, _n, _u, _r in CURRENT_MATERIALS]).count(),
            len(CURRENT_MATERIALS),
        )
        self.assertEqual(
            Supplier.objects.filter(code__in=[code for code, _name in CURRENT_SUPPLIERS]).count(),
            len(CURRENT_SUPPLIERS),
        )
        self.assertEqual(get_user_model().objects.count(), users_before)
        self.assertEqual(Group.objects.count(), groups_before)
        self.assertEqual(AuditLog.objects.count(), audit_before)
        self.assertTrue(
            Material.objects.filter(
                code="DEMO-MAT-001", stock_on_hand=0, is_non_standard=False
            ).exists()
        )
        self.assertEqual(StockMovement.objects.count(), 0)
        self.assertEqual(MaterialNeed.objects.count(), 0)

    def test_replace_removes_only_exact_unreferenced_legacy_rows(self):
        unreferenced = Department.objects.create(
            code="DEMO-ELEC", name="DEMO - Electrical"
        )
        legacy_material = Material.objects.create(
            code="DEMO-MAT-001",
            name="DEMO - Bearing 6204",
            unit="pcs",
            reorder_level=8,
        )
        referenced_department = Department.objects.create(
            code="DEMO-PROC", name="DEMO - Procurement"
        )
        referenced_material = Material.objects.create(
            code="DEMO-MAT-002",
            name="DEMO - Hydraulic Hose 1/2 in",
            unit="m",
            reorder_level=5,
        )
        unrelated_department = Department.objects.create(
            code="OPS", name="Operations"
        )
        unrelated_material = Material.objects.create(
            code="REAL-MAT", name="Real bearing", unit="pcs"
        )
        user = make_user("cleanup_user", "enduser-maintenance-lead", referenced_department)
        need = make_need(
            user,
            referenced_department,
            referenced_material,
            description="Referenced legacy demo",
        )

        with self._apply_env():
            output = self._run("--apply", "--replace")

        self.assertIn("Removed departments=", output)
        self.assertFalse(Department.objects.filter(pk=unreferenced.pk).exists())
        self.assertFalse(Material.objects.filter(pk=legacy_material.pk).exists())
        self.assertTrue(Department.objects.filter(pk=referenced_department.pk).exists())
        self.assertTrue(Material.objects.filter(pk=referenced_material.pk).exists())
        self.assertTrue(MaterialNeed.objects.filter(pk=need.pk).exists())
        self.assertTrue(Department.objects.filter(pk=unrelated_department.pk).exists())
        self.assertTrue(Material.objects.filter(pk=unrelated_material.pk).exists())
        self.assertEqual(
            Department.objects.filter(code__in=[code for code, _name in CURRENT_DEPARTMENTS]).count(),
            len(CURRENT_DEPARTMENTS),
        )

    def test_replace_dry_run_plans_cleanup_without_deleting(self):
        legacy = Department.objects.create(code="DEMO-ELEC", name="DEMO - Electrical")
        output = self._run("--replace")
        self.assertIn("Remove candidates", output)
        self.assertIn("DRY RUN", output)
        self.assertTrue(Department.objects.filter(pk=legacy.pk).exists())

    def test_apply_without_replace_preserves_legacy_rows(self):
        legacy = Department.objects.create(code="DEMO-ELEC", name="DEMO - Electrical")
        with self._apply_env():
            self._run("--apply")
        self.assertTrue(Department.objects.filter(pk=legacy.pk).exists())

    def test_unmarked_demo_looking_rows_are_not_deleted(self):
        custom = Department.objects.create(
            code="DEMO-ELEC", name="Custom electrical department"
        )
        with self._apply_env():
            self._run("--apply", "--replace")
        self.assertTrue(Department.objects.filter(pk=custom.pk).exists())

    def test_relevant_reference_models_are_visible_in_admin(self):
        self.assertIn(Department, admin.site._registry)
        self.assertIn(Material, admin.site._registry)
        self.assertIn(Supplier, admin.site._registry)
