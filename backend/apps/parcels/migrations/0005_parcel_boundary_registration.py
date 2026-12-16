from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("parcels", "0004_parcel_boundary_verification"),
    ]

    operations = [
        migrations.AddField(model_name="parcel", name="boundary_calculated_area_sqm", field=models.DecimalField(blank=True, decimal_places=4, max_digits=18, null=True)),
        migrations.AddField(model_name="parcel", name="boundary_datum", field=models.CharField(blank=True, max_length=100)),
        migrations.AddField(model_name="parcel", name="boundary_geometry", field=models.JSONField(blank=True, default=dict)),
        migrations.AddField(model_name="parcel", name="boundary_geometry_version", field=models.PositiveIntegerField(default=0)),
        migrations.AddField(model_name="parcel", name="boundary_points", field=models.JSONField(blank=True, default=list)),
        migrations.AddField(model_name="parcel", name="boundary_registered_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(model_name="parcel", name="boundary_registration_method", field=models.CharField(blank=True, choices=[("manual", "Manual coordinate entry"), ("survey_transcription", "Transcribed from survey plan"), ("spatial_import", "Spatial coordinate import")], max_length=32)),
        migrations.AddField(model_name="parcel", name="boundary_status", field=models.CharField(choices=[("not_registered", "Not Registered"), ("draft", "Draft"), ("pending_review", "Pending Review"), ("under_review", "Under Review"), ("verified", "Verified"), ("rejected", "Rejected"), ("disputed", "Disputed")], default="not_registered", max_length=20)),
        migrations.AddField(model_name="parcel", name="boundary_submitted_by", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="submitted_parcel_boundaries", to=settings.AUTH_USER_MODEL)),
        migrations.AddField(model_name="parcel", name="boundary_validation_warnings", field=models.JSONField(blank=True, default=list)),
        migrations.CreateModel(
            name="ParcelBoundaryVersion",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("version", models.PositiveIntegerField()), ("geometry", models.JSONField(blank=True, default=dict)),
                ("points", models.JSONField(blank=True, default=list)), ("coordinate_reference_system", models.CharField(max_length=150)),
                ("datum", models.CharField(blank=True, max_length=100)), ("registration_method", models.CharField(choices=[("manual", "Manual coordinate entry"), ("survey_transcription", "Transcribed from survey plan"), ("spatial_import", "Spatial coordinate import")], max_length=32)),
                ("calculated_area_sqm", models.DecimalField(blank=True, decimal_places=4, max_digits=18, null=True)),
                ("validation_warnings", models.JSONField(blank=True, default=list)), ("status", models.CharField(choices=[("not_registered", "Not Registered"), ("draft", "Draft"), ("pending_review", "Pending Review"), ("under_review", "Under Review"), ("verified", "Verified"), ("rejected", "Rejected"), ("disputed", "Disputed")], max_length=20)),
                ("reason", models.TextField(blank=True)), ("review_notes", models.TextField(blank=True)),
                ("submitted_at", models.DateTimeField(auto_now_add=True)), ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("parcel", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="boundary_versions", to="parcels.parcel")),
                ("reviewed_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="parcel_boundary_versions_reviewed", to=settings.AUTH_USER_MODEL)),
                ("submitted_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="parcel_boundary_versions_submitted", to=settings.AUTH_USER_MODEL)),
            ],
            options={"db_table": "records_parcelboundaryversion", "ordering": ("-version",)},
        ),
        migrations.AddConstraint(model_name="parcelboundaryversion", constraint=models.UniqueConstraint(fields=("parcel", "version"), name="parcel_boundary_version_uniq")),
    ]
