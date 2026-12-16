from django.urls import path

from . import views

urlpatterns = [
    path("parcels/", views.parcels, name="parcels"),
    path("companies/<int:company_id>/parcels/", views.company_parcels, name="company-parcels"),
    path("companies/<int:company_id>/parcels/<int:parcel_id>/passport/", views.company_parcel_passport, name="company-parcel-passport"),
    path("companies/<int:company_id>/parcels/<int:parcel_id>/boundary/", views.company_parcel_boundary, name="company-parcel-boundary"),
    path("companies/<int:company_id>/parcels/<int:parcel_id>/boundary/draft/", views.company_parcel_boundary_draft, name="company-parcel-boundary-draft"),
    path("companies/<int:company_id>/parcels/<int:parcel_id>/boundary/submit/", views.company_parcel_boundary_submit, name="company-parcel-boundary-submit"),
    path("companies/<int:company_id>/parcels/<int:parcel_id>/boundary/review/", views.company_parcel_boundary_review, name="company-parcel-boundary-review"),
    path("companies/<int:company_id>/parcels/<int:parcel_id>/boundary/history/", views.company_parcel_boundary_history, name="company-parcel-boundary-history"),
]
