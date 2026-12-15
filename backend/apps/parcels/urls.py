from django.urls import path

from . import views

urlpatterns = [
    path("parcels/", views.parcels, name="parcels"),
    path("companies/<int:company_id>/parcels/", views.company_parcels, name="company-parcels"),
    path("companies/<int:company_id>/parcels/<int:parcel_id>/passport/", views.company_parcel_passport, name="company-parcel-passport"),
    path("companies/<int:company_id>/parcels/<int:parcel_id>/boundary/", views.company_parcel_boundary, name="company-parcel-boundary"),
]
