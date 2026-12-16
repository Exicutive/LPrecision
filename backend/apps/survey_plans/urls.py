from django.urls import path

from . import views

urlpatterns = [
    path("my-property/<int:allocation_id>/survey-plans/", views.recipient_survey_plan_upload, name="recipient-survey-plan-upload"),
    path("my-property/<int:allocation_id>/survey-plans/<uuid:survey_plan_id>/", views.recipient_survey_plan_detail, name="recipient-survey-plan-detail"),
    path("my-property/<int:allocation_id>/survey-plans/<uuid:survey_plan_id>/download/", views.recipient_survey_plan_download, name="recipient-survey-plan-download"),
    path("companies/<int:company_id>/survey-plans/<uuid:survey_plan_id>/download/", views.company_survey_plan_download, name="company-survey-plan-download"),
    path("companies/<int:company_id>/parcels/<int:parcel_id>/survey-plans/", views.company_survey_plan_upload, name="company-survey-plan-upload"),
]
