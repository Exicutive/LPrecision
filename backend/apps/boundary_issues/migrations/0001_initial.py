import django.core.validators
import django.db.models.deletion
import apps.boundary_issues.storage
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("allocations", "0002_initial"),
        ("parcels", "0005_parcel_boundary_registration"),
        ("survey_plans", "0005_survey_coordinate_provenance"),
    ]

    operations = [
        migrations.CreateModel(
            name="BoundaryIssue",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("reference", models.CharField(editable=False, max_length=30, unique=True)),
                ("category", models.CharField(choices=[("physical_mismatch", "Physical boundary does not match the registered map"), ("missing_beacon", "Missing or misplaced beacon"), ("suspected_overlap", "Suspected plot overlap"), ("incorrect_identification", "Incorrect plot identification"), ("gps_inconsistency", "GPS position appears inconsistent"), ("survey_discrepancy", "Survey information discrepancy"), ("other", "Other")], max_length=32)),
                ("description", models.TextField()),
                ("photograph", models.FileField(blank=True, storage=apps.boundary_issues.storage.PrivateBoundaryIssueStorage(), upload_to="boundary-issues/photos/%Y/%m/")),
                ("supporting_document", models.FileField(blank=True, storage=apps.boundary_issues.storage.PrivateBoundaryIssueStorage(), upload_to="boundary-issues/documents/%Y/%m/")),
                ("gps_permission_granted", models.BooleanField(default=False)),
                ("gps_latitude", models.DecimalField(blank=True, decimal_places=7, max_digits=10, null=True, validators=[django.core.validators.MinValueValidator(-90), django.core.validators.MaxValueValidator(90)])),
                ("gps_longitude", models.DecimalField(blank=True, decimal_places=7, max_digits=10, null=True, validators=[django.core.validators.MinValueValidator(-180), django.core.validators.MaxValueValidator(180)])),
                ("gps_accuracy_m", models.DecimalField(blank=True, decimal_places=2, max_digits=10, null=True, validators=[django.core.validators.MinValueValidator(0)])),
                ("status", models.CharField(choices=[("submitted", "Submitted"), ("under_review", "Under Review"), ("awaiting_information", "Awaiting Additional Information"), ("referred_to_surveyor", "Referred to Surveyor"), ("resolved", "Resolved"), ("rejected", "Rejected")], default="submitted", max_length=32)),
                ("internal_review_notes", models.TextField(blank=True)), ("recipient_update", models.TextField(blank=True)), ("resolution_notes", models.TextField(blank=True)),
                ("submitted_at", models.DateTimeField(auto_now_add=True)), ("updated_at", models.DateTimeField(auto_now=True)),
                ("allocation", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="boundary_issues", to="allocations.allocation")),
                ("parcel", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="boundary_issues", to="parcels.parcel")),
                ("survey_plan", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="boundary_issues", to="survey_plans.surveyplan")),
            ],
            options={"db_table": "records_boundaryissue", "ordering": ("-submitted_at",)},
        ),
        migrations.CreateModel(
            name="BoundaryIssueEvent",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("previous_status", models.CharField(blank=True, max_length=32)),
                ("new_status", models.CharField(choices=[("submitted", "Submitted"), ("under_review", "Under Review"), ("awaiting_information", "Awaiting Additional Information"), ("referred_to_surveyor", "Referred to Surveyor"), ("resolved", "Resolved"), ("rejected", "Rejected")], max_length=32)),
                ("notes", models.TextField(blank=True)), ("created_at", models.DateTimeField(auto_now_add=True)),
                ("actor", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL)),
                ("issue", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="events", to="boundary_issues.boundaryissue")),
            ], options={"db_table": "records_boundaryissueevent", "ordering": ("-created_at",)},
        ),
        migrations.AddIndex(model_name="boundaryissue", index=models.Index(fields=["parcel", "status", "-submitted_at"], name="boundary_issue_parcel_idx")),
        migrations.AddIndex(model_name="boundaryissue", index=models.Index(fields=["allocation", "-submitted_at"], name="boundary_issue_alloc_date_idx")),
        migrations.AddIndex(model_name="boundaryissueevent", index=models.Index(fields=["issue", "-created_at"], name="boundary_issue_event_idx")),
    ]
