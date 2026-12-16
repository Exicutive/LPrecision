from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("parcels", "0005_parcel_boundary_registration"),
        ("survey_plans", "0002_surveyplan_submitted_boundary_coordinates"),
    ]

    operations = [
        migrations.CreateModel(
            name="SurveyParcelComparison",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("survey_plan_version", models.CharField(max_length=100)),
                ("parcel_geometry_version", models.PositiveIntegerField(default=0)),
                ("compared_at", models.DateTimeField(auto_now_add=True)),
                ("parameters", models.JSONField(default=dict)),
                ("results", models.JSONField(default=dict)),
                ("result_status", models.CharField(choices=[("consistent", "Match appears consistent"), ("boundary_discrepancy", "Possible boundary discrepancy"), ("area_discrepancy", "Area discrepancy"), ("possible_overlap", "Possible overlap"), ("missing_information", "Missing comparison information"), ("crs_mismatch", "CRS mismatch"), ("invalid_geometry", "Invalid geometry"), ("requires_surveyor_review", "Requires surveyor review")], max_length=32)),
                ("decision", models.CharField(choices=[("pending", "Pending review"), ("accepted", "Accepted for company record"), ("requires_surveyor_review", "Requires surveyor review"), ("rejected", "Rejected")], default="pending", max_length=32)),
                ("notes", models.TextField(blank=True)),
                ("reviewed_at", models.DateTimeField(blank=True, null=True)),
                ("parcel", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="survey_comparisons", to="parcels.parcel")),
                ("reviewed_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="survey_parcel_comparisons_reviewed", to=settings.AUTH_USER_MODEL)),
                ("survey_plan", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="parcel_comparisons", to="survey_plans.surveyplan")),
            ],
            options={"db_table": "records_surveyparcelcomparison", "ordering": ("-compared_at",)},
        ),
        migrations.AddIndex(model_name="surveyparcelcomparison", index=models.Index(fields=["survey_plan", "-compared_at"], name="survey_compare_plan_date_idx")),
        migrations.AddIndex(model_name="surveyparcelcomparison", index=models.Index(fields=["parcel", "-compared_at"], name="survey_compare_parcel_date_idx")),
    ]
