from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("survey_plans", "0003_surveyparcelcomparison")]

    operations = [
        migrations.AddField(
            model_name="surveyplan", name="survey_boundary_points",
            field=models.JSONField(blank=True, default=list),
        ),
    ]
