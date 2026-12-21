from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("survey_plans", "0004_surveyplan_survey_boundary_points"),
    ]

    operations = [
        migrations.CreateModel(
            name="SurveyPlanCoordinateSet",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("points", models.JSONField(default=list)), ("geometry", models.JSONField(default=dict)),
                ("coordinate_reference_system", models.CharField(max_length=150)), ("datum", models.CharField(blank=True, max_length=100)),
                ("source", models.CharField(choices=[("manual_transcription", "Manually transcribed from survey plan"), ("spatial_import", "Spatial coordinate import"), ("independently_supplied", "Independently supplied")], max_length=32)),
                ("source_document_version", models.CharField(blank=True, max_length=64)),
                ("independence", models.CharField(choices=[("unknown", "Independence not established"), ("same_as_parcel", "Same source as parcel boundary"), ("independent", "Independent of parcel boundary")], default="unknown", max_length=20)),
                ("notes", models.TextField(blank=True)), ("entered_at", models.DateTimeField(auto_now_add=True)),
                ("entered_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="survey_coordinate_sets_entered", to=settings.AUTH_USER_MODEL)),
                ("survey_plan", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="coordinate_sets", to="survey_plans.surveyplan")),
            ], options={"db_table": "records_surveyplancoordinateset", "ordering": ("-entered_at",)},
        ),
        migrations.AddIndex(model_name="surveyplancoordinateset", index=models.Index(fields=["survey_plan", "-entered_at"], name="survey_coord_plan_date_idx")),
        migrations.AddField(model_name="surveyparcelcomparison", name="coordinate_provenance", field=models.JSONField(default=dict)),
        migrations.AddField(model_name="surveyparcelcomparison", name="survey_coordinate_set", field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="comparisons", to="survey_plans.surveyplancoordinateset")),
        migrations.AlterField(model_name="surveyparcelcomparison", name="result_status", field=models.CharField(choices=[("consistent", "Match appears consistent"), ("boundary_discrepancy", "Possible boundary discrepancy"), ("area_discrepancy", "Area discrepancy"), ("possible_overlap", "Possible overlap"), ("missing_information", "Missing comparison information"), ("crs_mismatch", "CRS mismatch"), ("invalid_geometry", "Invalid geometry"), ("beacon_mismatch", "Beacon mismatch"), ("insufficient_evidence", "Insufficient evidence"), ("requires_surveyor_review", "Requires surveyor review")], max_length=32)),
        migrations.AlterField(model_name="surveyplan", name="verification_status", field=models.CharField(choices=[("pending", "Pending Verification"), ("under_review", "Under Review"), ("consistent", "Consistent"), ("discrepancy_found", "Discrepancy Found"), ("insufficient_information", "Insufficient Information"), ("referred_to_surveyor", "Referred to Surveyor"), ("verified", "Verified"), ("rejected", "Rejected"), ("disputed", "Disputed")], default="pending", max_length=32)),
        migrations.AlterField(model_name="surveyplanverificationevent", name="new_status", field=models.CharField(choices=[("pending", "Pending Verification"), ("under_review", "Under Review"), ("consistent", "Consistent"), ("discrepancy_found", "Discrepancy Found"), ("insufficient_information", "Insufficient Information"), ("referred_to_surveyor", "Referred to Surveyor"), ("verified", "Verified"), ("rejected", "Rejected"), ("disputed", "Disputed")], max_length=32)),
    ]
