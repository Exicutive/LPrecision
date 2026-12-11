from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from apps.platform_admin.models import PlatformAdministrator


class Command(BaseCommand):
    help = "Grant Platform Admin access to an existing account by email."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True, help="Email address of the existing account.")

    def handle(self, *args, **options):
        email = options["email"].strip()
        if not email:
            raise CommandError("Email address cannot be empty.")

        User = get_user_model()
        user = User.objects.filter(email__iexact=email).first()
        if user is None:
            raise CommandError(f"No account exists with email address {email!r}.")

        _, created = PlatformAdministrator.objects.update_or_create(
            user=user,
            defaults={"is_active": True},
        )
        action = "Granted" if created else "Activated"
        self.stdout.write(self.style.SUCCESS(f"{action} Platform Admin access for {user.email or user.username}."))
