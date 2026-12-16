from django.core.validators import MinValueValidator
from django.db import models
from django.conf import settings
import uuid

from apps.estates.models import Estate


class Parcel(models.Model):
    """An approved parcel record. Boundary data is optional until imported."""

    class Status(models.TextChoices):
        AVAILABLE = "available", "Available"
        RESERVED = "reserved", "Reserved"
        ALLOCATED = "allocated", "Allocated"
        ARCHIVED = "archived", "Archived"

    class BoundaryStatus(models.TextChoices):
        NOT_REGISTERED = "not_registered", "Not Registered"
        DRAFT = "draft", "Draft"
        PENDING_REVIEW = "pending_review", "Pending Review"
        UNDER_REVIEW = "under_review", "Under Review"
        VERIFIED = "verified", "Verified"
        REJECTED = "rejected", "Rejected"
        DISPUTED = "disputed", "Disputed"

    class BoundaryMethod(models.TextChoices):
        MANUAL = "manual", "Manual coordinate entry"
        SURVEY_TRANSCRIPTION = "survey_transcription", "Transcribed from survey plan"
        SPATIAL_IMPORT = "spatial_import", "Spatial coordinate import"

    estate = models.ForeignKey(Estate, on_delete=models.PROTECT, related_name="parcels")
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    name = models.CharField(max_length=200, blank=True)
    plot_number = models.CharField(max_length=60)
    block = models.CharField(max_length=60, blank=True)
    area_sqm = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )
    property_type = models.CharField(max_length=100, blank=True)
    plot_details = models.TextField(blank=True)
    special_requests = models.TextField(blank=True)
    features = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.AVAILABLE)
    survey_reference = models.CharField(max_length=100, blank=True)
    boundary_coordinates = models.JSONField(default=list, blank=True)
    boundary_coordinate_reference_system = models.CharField(max_length=50, blank=True)
    boundary_verification_status = models.CharField(
        max_length=16,
        choices=(("unverified", "Unverified"), ("verified", "Verified")),
        default="unverified",
    )
    boundary_verification_notes = models.TextField(blank=True)
    boundary_verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="verified_parcel_boundaries",
    )
    boundary_verified_at = models.DateTimeField(null=True, blank=True)
    # GeoJSON is intentionally stored as JSON: this deployment uses the existing
    # database without PostGIS.  It remains portable and preserves the submitted CRS.
    boundary_geometry = models.JSONField(default=dict, blank=True)
    boundary_points = models.JSONField(default=list, blank=True)
    boundary_registration_method = models.CharField(
        max_length=32, choices=BoundaryMethod.choices, blank=True
    )
    boundary_datum = models.CharField(max_length=100, blank=True)
    boundary_status = models.CharField(
        max_length=20, choices=BoundaryStatus.choices, default=BoundaryStatus.NOT_REGISTERED
    )
    boundary_registered_at = models.DateTimeField(null=True, blank=True)
    boundary_submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="submitted_parcel_boundaries",
    )
    boundary_calculated_area_sqm = models.DecimalField(
        max_digits=18, decimal_places=4, null=True, blank=True
    )
    boundary_validation_warnings = models.JSONField(default=list, blank=True)
    boundary_geometry_version = models.PositiveIntegerField(default=0)
    original_boundary_coordinates = models.JSONField(default=list, blank=True)
    perimeter_m = models.DecimalField(max_digits=14, decimal_places=3, null=True, blank=True)
    source_master_plan = models.ForeignKey(
        "master_layouts.EstateMasterPlan", on_delete=models.PROTECT, null=True, blank=True, related_name="published_parcels"
    )
    extraction_status = models.CharField(max_length=16, default="approved")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "records_parcel"
        ordering = ("estate__name", "block", "plot_number")
        constraints = [
            models.UniqueConstraint(
                fields=("estate", "plot_number"),
                name="unique_plot_number_per_estate",
            )
        ]
        indexes = [
            models.Index(fields=("estate", "status"), name="parcel_estate_status_idx"),
            models.Index(fields=("status", "updated_at"), name="parcel_status_updated_idx"),
        ]

    def __str__(self):
        return f"{self.estate.name} — {self.plot_number}"


class ParcelBoundaryVersion(models.Model):
    """Immutable snapshot of every submitted or reviewed parcel boundary."""

    parcel = models.ForeignKey(Parcel, on_delete=models.PROTECT, related_name="boundary_versions")
    version = models.PositiveIntegerField()
    geometry = models.JSONField(default=dict, blank=True)
    points = models.JSONField(default=list, blank=True)
    coordinate_reference_system = models.CharField(max_length=150)
    datum = models.CharField(max_length=100, blank=True)
    registration_method = models.CharField(max_length=32, choices=Parcel.BoundaryMethod.choices)
    calculated_area_sqm = models.DecimalField(max_digits=18, decimal_places=4, null=True, blank=True)
    validation_warnings = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=20, choices=Parcel.BoundaryStatus.choices)
    reason = models.TextField(blank=True)
    review_notes = models.TextField(blank=True)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="parcel_boundary_versions_submitted",
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="parcel_boundary_versions_reviewed",
    )
    submitted_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "records_parcelboundaryversion"
        ordering = ("-version",)
        constraints = [
            models.UniqueConstraint(fields=("parcel", "version"), name="parcel_boundary_version_uniq"),
        ]
