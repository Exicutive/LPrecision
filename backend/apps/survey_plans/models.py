from django.conf import settings
from django.core.validators import MinValueValidator
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
import uuid

from apps.allocations.models import Allocation
from apps.companies.models import Company
from apps.estates.models import Estate
from apps.parcels.models import Parcel
from apps.survey_plans.storage import PrivateSurveyPlanStorage


class SurveyPlan(models.Model):
    """A survey document associated with one allocated parcel."""

    class AreaUnit(models.TextChoices):
        SQUARE_METRES = "sqm", "Square metres"
        HECTARES = "ha", "Hectares"
        ACRES = "acres", "Acres"
        SQUARE_FEET = "sqft", "Square feet"

    class VerificationStatus(models.TextChoices):
        PENDING = "pending", "Pending Verification"
        UNDER_REVIEW = "under_review", "Under Review"
        CONSISTENT = "consistent", "Consistent"
        DISCREPANCY_FOUND = "discrepancy_found", "Discrepancy Found"
        INSUFFICIENT_INFORMATION = "insufficient_information", "Insufficient Information"
        REFERRED_TO_SURVEYOR = "referred_to_surveyor", "Referred to Surveyor"
        VERIFIED = "verified", "Verified"
        REJECTED = "rejected", "Rejected"
        DISPUTED = "disputed", "Disputed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="survey_plans")
    estate = models.ForeignKey(Estate, on_delete=models.PROTECT, related_name="survey_plans")
    parcel = models.ForeignKey(
        Parcel, on_delete=models.PROTECT, related_name="survey_plans", null=True, blank=True
    )
    allocation = models.ForeignKey(
        Allocation, on_delete=models.PROTECT, related_name="survey_plans", null=True, blank=True
    )
    name = models.CharField(max_length=255)
    reference = models.CharField(max_length=100, blank=True)
    survey_plan_number = models.CharField(max_length=100, blank=True)
    surveyor_full_name = models.CharField(max_length=200, blank=True)
    surveyor_registration_number = models.CharField(max_length=100, blank=True)
    survey_date = models.DateField(null=True, blank=True)
    state = models.CharField(max_length=100, blank=True)
    local_government_area = models.CharField(max_length=100, blank=True)
    location_description = models.TextField(blank=True)
    stated_area = models.DecimalField(
        max_digits=18,
        decimal_places=4,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )
    area_unit = models.CharField(
        max_length=8, choices=AreaUnit.choices, default=AreaUnit.SQUARE_METRES, blank=True
    )
    coordinate_reference_system = models.CharField(max_length=150, blank=True)
    datum = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)
    submitted_boundary_coordinates = models.JSONField(default=list, blank=True)
    # Explicitly transcribed points.  Documents are never OCR-extracted into this field.
    survey_boundary_points = models.JSONField(default=list, blank=True)
    original_filename = models.CharField(max_length=255, blank=True)
    document = models.FileField(
        upload_to="survey-plans/%Y/%m/", storage=PrivateSurveyPlanStorage(), blank=True
    )
    file_format = models.CharField(max_length=20, blank=True)
    file_size = models.PositiveBigIntegerField(default=0)
    checksum = models.CharField(max_length=64, blank=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="survey_plans_uploaded"
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)
    verification_status = models.CharField(
        max_length=32,
        choices=VerificationStatus.choices,
        default=VerificationStatus.PENDING,
    )
    verification_notes = models.TextField(blank=True)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="survey_plans_verified",
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    extracted_metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "records_surveyplan"
        ordering = ("-uploaded_at",)
        constraints = [
            models.UniqueConstraint(
                fields=("company", "survey_plan_number"),
                condition=~Q(survey_plan_number=""),
                name="survey_company_plan_number_uniq",
            ),
            models.UniqueConstraint(
                fields=("allocation", "checksum"),
                condition=Q(allocation__isnull=False) & ~Q(checksum=""),
                name="survey_allocation_checksum_uniq",
            ),
        ]
        indexes = [
            models.Index(fields=("company", "estate", "-uploaded_at"), name="survey_company_estate_idx"),
            models.Index(fields=("company", "verification_status"), name="survey_company_status_idx"),
            models.Index(fields=("allocation", "verification_status"), name="survey_alloc_status_idx"),
        ]

    def clean(self):
        super().clean()
        if self.estate_id and self.company_id and self.estate.company_id != self.company_id:
            raise ValidationError("The survey plan estate must belong to its company.")
        if self.parcel_id and self.estate_id and self.parcel.estate_id != self.estate_id:
            raise ValidationError("The survey plan parcel must belong to its estate.")
        if self.allocation_id:
            if self.allocation.parcel_id != self.parcel_id:
                raise ValidationError("The survey plan allocation must match its parcel.")
            if self.allocation.parcel.estate_id != self.estate_id:
                raise ValidationError("The survey plan allocation must belong to its estate.")
            if self.allocation.parcel.estate.company_id != self.company_id:
                raise ValidationError("The survey plan allocation must belong to its company.")

    def save(self, *args, **kwargs):
        self.full_clean(exclude=("document",))
        return super().save(*args, **kwargs)


class SurveyPlanVerificationEvent(models.Model):
    survey_plan = models.ForeignKey(
        SurveyPlan, on_delete=models.PROTECT, related_name="verification_history"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="survey_plan_verification_events",
    )
    previous_status = models.CharField(max_length=20, blank=True)
    new_status = models.CharField(max_length=32, choices=SurveyPlan.VerificationStatus.choices)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "records_surveyplanverificationevent"
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=("survey_plan", "-created_at"), name="survey_verify_plan_date_idx"),
        ]


class SurveyPlanCoordinateSet(models.Model):
    """A provenance-preserving coordinate set independently recorded for a survey plan."""

    class Source(models.TextChoices):
        MANUAL_TRANSCRIPTION = "manual_transcription", "Manually transcribed from survey plan"
        SPATIAL_IMPORT = "spatial_import", "Spatial coordinate import"
        INDEPENDENTLY_SUPPLIED = "independently_supplied", "Independently supplied"

    class Independence(models.TextChoices):
        UNKNOWN = "unknown", "Independence not established"
        SAME_AS_PARCEL = "same_as_parcel", "Same source as parcel boundary"
        INDEPENDENT = "independent", "Independent of parcel boundary"

    survey_plan = models.ForeignKey(SurveyPlan, on_delete=models.PROTECT, related_name="coordinate_sets")
    points = models.JSONField(default=list)
    geometry = models.JSONField(default=dict)
    coordinate_reference_system = models.CharField(max_length=150)
    datum = models.CharField(max_length=100, blank=True)
    source = models.CharField(max_length=32, choices=Source.choices)
    source_document_version = models.CharField(max_length=64, blank=True)
    independence = models.CharField(max_length=20, choices=Independence.choices, default=Independence.UNKNOWN)
    notes = models.TextField(blank=True)
    entered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="survey_coordinate_sets_entered",
    )
    entered_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "records_surveyplancoordinateset"
        ordering = ("-entered_at",)
        indexes = [models.Index(fields=("survey_plan", "-entered_at"), name="survey_coord_plan_date_idx")]


class SurveyParcelComparison(models.Model):
    """An immutable survey-to-approved-parcel comparison, with review metadata."""

    class ResultStatus(models.TextChoices):
        CONSISTENT = "consistent", "Match appears consistent"
        BOUNDARY_DISCREPANCY = "boundary_discrepancy", "Possible boundary discrepancy"
        AREA_DISCREPANCY = "area_discrepancy", "Area discrepancy"
        POSSIBLE_OVERLAP = "possible_overlap", "Possible overlap"
        MISSING_INFORMATION = "missing_information", "Missing comparison information"
        CRS_MISMATCH = "crs_mismatch", "CRS mismatch"
        INVALID_GEOMETRY = "invalid_geometry", "Invalid geometry"
        BEACON_MISMATCH = "beacon_mismatch", "Beacon mismatch"
        INSUFFICIENT_EVIDENCE = "insufficient_evidence", "Insufficient evidence"
        REQUIRES_SURVEYOR_REVIEW = "requires_surveyor_review", "Requires surveyor review"

    class Decision(models.TextChoices):
        PENDING = "pending", "Pending review"
        ACCEPTED = "accepted", "Accepted for company record"
        REQUIRES_SURVEYOR_REVIEW = "requires_surveyor_review", "Requires surveyor review"
        REJECTED = "rejected", "Rejected"

    survey_plan = models.ForeignKey(SurveyPlan, on_delete=models.PROTECT, related_name="parcel_comparisons")
    survey_coordinate_set = models.ForeignKey(
        SurveyPlanCoordinateSet, on_delete=models.PROTECT, null=True, blank=True, related_name="comparisons"
    )
    parcel = models.ForeignKey(Parcel, on_delete=models.PROTECT, related_name="survey_comparisons")
    survey_plan_version = models.CharField(max_length=100)
    parcel_geometry_version = models.PositiveIntegerField(default=0)
    compared_at = models.DateTimeField(auto_now_add=True)
    parameters = models.JSONField(default=dict)
    coordinate_provenance = models.JSONField(default=dict)
    results = models.JSONField(default=dict)
    result_status = models.CharField(max_length=32, choices=ResultStatus.choices)
    decision = models.CharField(max_length=32, choices=Decision.choices, default=Decision.PENDING)
    notes = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="survey_parcel_comparisons_reviewed",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "records_surveyparcelcomparison"
        ordering = ("-compared_at",)
        indexes = [
            models.Index(fields=("survey_plan", "-compared_at"), name="survey_compare_plan_date_idx"),
            models.Index(fields=("parcel", "-compared_at"), name="survey_compare_parcel_date_idx"),
        ]
