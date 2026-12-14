from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("accounts", "0003_authratelimit"),
    ]

    operations = [
        migrations.CreateModel(
            name="ResidentNotificationPreference",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("email_enabled", models.BooleanField(default=False)),
                ("allocation_updates", models.BooleanField(default=True)),
                ("document_updates", models.BooleanField(default=True)),
                ("property_updates", models.BooleanField(default=True)),
                ("estate_announcements", models.BooleanField(default=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("user", models.OneToOneField(
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name="resident_notification_preferences",
                    to=settings.AUTH_USER_MODEL,
                )),
            ],
        ),
    ]
