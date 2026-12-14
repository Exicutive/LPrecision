from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("parcels", "0003_parcel_manual_listing_fields"),
    ]

    operations = [
        migrations.AddField(
            model_name="parcel",
            name="boundary_verification_status",
            field=models.CharField(
                choices=[("unverified", "Unverified"), ("verified", "Verified")],
                default="unverified",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="parcel",
            name="boundary_verification_notes",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="parcel",
            name="boundary_verified_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="parcel",
            name="boundary_verified_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="verified_parcel_boundaries",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
    ]
