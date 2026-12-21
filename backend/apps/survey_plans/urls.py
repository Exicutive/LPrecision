from django.urls import path

from . import views

urlpatterns = [
    path("my-property/<int:allocation_id>/survey-plans/", views.recipient_survey_plan_upload, name="recipient-survey-plan-upload"),
    path("my-property/<int:allocation_id>/survey-plans/<uuid:survey_plan_id>/", views.recipient_survey_plan_detail, name="recipient-survey-plan-detail"),
    path("my-property/<int:allocation_id>/survey-plans/<uuid:survey_plan_id>/download/", views.recipient_survey_plan_download, name="recipient-survey-plan-download"),
    path("companies/<int:company_id>/survey-plans/<uuid:survey_plan_id>/download/", views.company_survey_plan_download, name="company-survey-plan-download"),
    path("companies/<int:company_id>/survey-plans/<uuid:survey_plan_id>/comparisons/", views.company_survey_plan_comparisons, name="company-survey-plan-comparisons"),
    path("companies/<int:company_id>/survey-plans/<uuid:survey_plan_id>/comparisons/<int:comparison_id>/review/", views.company_survey_plan_comparison_review, name="company-survey-plan-comparison-review"),
    path("companies/<int:company_id>/survey-plans/<uuid:survey_plan_id>/coordinates/", views.company_survey_plan_coordinates, name="company-survey-plan-coordinates"),
    path("companies/<int:company_id>/survey-plans/<uuid:survey_plan_id>/manual-review/", views.company_survey_plan_manual_review, name="company-survey-plan-manual-review"),
    path("companies/<int:company_id>/parcels/<int:parcel_id>/survey-plans/", views.company_survey_plan_upload, name="company-survey-plan-upload"),
]
