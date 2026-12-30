import uuid

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.core.exceptions import ValidationError

from apps.allocations.models import Allocation
from apps.parcels.models import Parcel
from apps.survey_plans.models import SurveyPlan
from .storage import PrivateBoundaryIssueStorage


class BoundaryIssue(models.Model):
    """A recipient-raised concern; it never changes a registered parcel boundary."""

    class Category(models.TextChoices):
        PHYSICAL_MISMATCH = "physical_mismatch", "Physical boundary does not match the registered map"
        MISSING_BEACON = "missing_beacon", "Missing or misplaced beacon"
        SUSPECTED_OVERLAP = "suspected_overlap", "Suspected plot overlap"
        INCORRECT_IDENTIFICATION = "incorrect_identification", "Incorrect plot identification"
        GPS_INCONSISTENCY = "gps_inconsistency", "GPS position appears inconsistent"
        SURVEY_DISCREPANCY = "survey_discrepancy", "Survey information discrepancy"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        SUBMITTED = "submitted", "Submitted"
        UNDER_REVIEW = "under_review", "Under Review"
        AWAITING_INFORMATION = "awaiting_information", "Awaiting Additional Information"
        REFERRED_TO_SURVEYOR = "referred_to_surveyor", "Referred to Surveyor"
        RESOLVED = "resolved", "Resolved"
        REJECTED = "rejected", "Rejected"

    reference = models.CharField(max_length=30, unique=True, editable=False)
    allocation = models.ForeignKey(Allocation, on_delete=models.PROTECT, related_name="boundary_issues")
    parcel = models.ForeignKey(Parcel, on_delete=models.PROTECT, related_name="boundary_issues")
    survey_plan = models.ForeignKey(
        SurveyPlan, on_delete=models.SET_NULL, null=True, blank=True, related_name="boundary_issues"
    )
    category = models.CharField(max_length=32, choices=Category.choices)
    description = models.TextField()
    photograph = models.FileField(
        upload_to="boundary-issues/photos/%Y/%m/", storage=PrivateBoundaryIssueStorage(), blank=True
    )
    supporting_document = models.FileField(
        upload_to="boundary-issues/documents/%Y/%m/", storage=PrivateBoundaryIssueStorage(), blank=True
    )
    gps_permission_granted = models.BooleanField(default=False)
    gps_latitude = models.DecimalField(
        max_digits=10, decimal_places=7, null=True, blank=True,
        validators=[MinValueValidator(-90), MaxValueValidator(90)],
    )
    gps_longitude = models.DecimalField(
        max_digits=10, decimal_places=7, null=True, blank=True,
        validators=[MinValueValidator(-180), MaxValueValidator(180)],
    )
    gps_accuracy_m = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)]
    )
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.SUBMITTED)
    internal_review_notes = models.TextField(blank=True)
    recipient_update = models.TextField(blank=True)
    recipient_response = models.TextField(blank=True)
    resolution_notes = models.TextField(blank=True)
    submitted_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "records_boundaryissue"
        ordering = ("-submitted_at",)
        indexes = [
            models.Index(fields=("parcel", "status", "-submitted_at"), name="boundary_issue_parcel_idx"),
            models.Index(fields=("allocation", "-submitted_at"), name="boundary_issue_alloc_date_idx"),
        ]

    def clean(self):
        super().clean()
        if self.allocation_id and self.parcel_id and self.allocation.parcel_id != self.parcel_id:
            raise ValidationError("The boundary issue allocation must belong to the reported parcel.")
        if self.survey_plan_id and (
            self.survey_plan.parcel_id != self.parcel_id
            or self.survey_plan.company_id != self.parcel.estate.company_id
        ):
            raise ValidationError("The linked survey plan must belong to the reported parcel and company.")

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = f"BI-{uuid.uuid4().hex[:12].upper()}"
        self.full_clean()
        super().save(*args, **kwargs)


class BoundaryIssueEvent(models.Model):
    issue = models.ForeignKey(BoundaryIssue, on_delete=models.PROTECT, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    previous_status = models.CharField(max_length=32, blank=True)
    new_status = models.CharField(max_length=32, choices=BoundaryIssue.Status.choices)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "records_boundaryissueevent"
        ordering = ("-created_at",)
        indexes = [models.Index(fields=("issue", "-created_at"), name="boundary_issue_event_idx")]
