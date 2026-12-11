from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command, CommandError
from django.test import TestCase, override_settings

from apps.platform_admin.models import PlatformAdministrator
from apps.platform_admin.permissions import is_platform_admin


class GrantPlatformAdminCommandTests(TestCase):
    @override_settings(PLATFORM_ADMIN_EMAILS=frozenset({"platform@example.com"}))
    def test_configured_platform_admin_email_is_case_insensitive(self):
        user = get_user_model().objects.create_user(
            username="platform@example.com",
            email="Platform@Example.com",
            password="A-strong-password-42!",
        )

        self.assertTrue(is_platform_admin(user))

    def test_grants_and_reactivates_role_for_existing_email(self):
        user = get_user_model().objects.create_user(
            username="platform@example.com",
            email="platform@example.com",
            password="A-strong-password-42!",
        )
        output = StringIO()

        call_command("grant_platform_admin", email="PLATFORM@example.com", stdout=output)
        role = PlatformAdministrator.objects.get(user=user)
        self.assertTrue(role.is_active)
        self.assertTrue(is_platform_admin(user))

        role.is_active = False
        role.save(update_fields=("is_active",))
        call_command("grant_platform_admin", email="platform@example.com", stdout=output)
        role.refresh_from_db()
        self.assertTrue(role.is_active)
        self.assertIn("Activated Platform Admin access", output.getvalue())

    def test_missing_account_fails_explicitly(self):
        with self.assertRaisesMessage(CommandError, "No account exists"):
            call_command("grant_platform_admin", email="missing@example.com")
