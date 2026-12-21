import json
import hashlib
import os
import secrets
import uuid
from decimal import Decimal, InvalidOperation
from datetime import timedelta

from django.contrib.auth import get_user_model, login
from django.contrib.auth.decorators import login_required
from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.core.mail import send_mail
from django.db import transaction
from django.http import FileResponse, JsonResponse
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from apps.allocations.models import Allocation, AllocationInvitation, PropertyInvitation
from apps.companies.models import Company, CompanyAdminInvitation, CompanyMembership
from apps.estates.models import Estate
from apps.master_layouts.models import (
    EstateMasterPlan,
    ExtractedParcelCandidate,
    MasterLayoutProcessingJob,
)
from apps.parcels.models import Parcel
from apps.platform_admin.models import PlatformAuditEvent, PlatformSetting
from apps.survey_plans.models import SurveyPlan, SurveyParcelComparison, SurveyPlanCoordinateSet
from apps.allocations.services import (
    create_allocation_invitation,
    schedule_allocation_invitation_delivery,
)
from apps.platform_admin.permissions import (
    company_admin_required,
    is_platform_admin,
    log_event,
    platform_admin_required,
)
from apps.master_layouts.services import (
    LayoutUploadError, MasterLayoutProcessingService, MasterLayoutUploadService, ParcelGenerationService,
)
from apps.survey_plans.services import (
    SurveyPlanUploadError,
    create_survey_plan,
    record_verification_change,
)
from apps.survey_plans.comparison import compare_survey_plan
from apps.parcels.boundary_services import BoundaryValidationError, validate_boundary_points
from apps.accounts.models import VerifiedEmail


User = get_user_model()


def _comparison_data(comparison):
    return {
        "id": comparison.pk,
        "survey_plan_id": str(comparison.survey_plan_id),
        "parcel_id": comparison.parcel_id,
        "survey_coordinate_set_id": comparison.survey_coordinate_set_id,
        "survey_plan_version": comparison.survey_plan_version,
        "parcel_geometry_version": comparison.parcel_geometry_version,
        "compared_at": comparison.compared_at.isoformat(),
        "parameters": comparison.parameters,
        "coordinate_provenance": comparison.coordinate_provenance,
        "result_status": comparison.result_status,
        "results": comparison.results,
        "decision": comparison.decision,
        "notes": comparison.notes or None,
        "reviewed_by": (comparison.reviewed_by.get_full_name() or comparison.reviewed_by.username) if comparison.reviewed_by_id else None,
        "reviewed_at": comparison.reviewed_at.isoformat() if comparison.reviewed_at else None,
    }


def _coordinate_set_data(coordinate_set):
    return {
        "id": coordinate_set.pk, "points": coordinate_set.points, "geometry": coordinate_set.geometry,
        "coordinate_reference_system": coordinate_set.coordinate_reference_system, "datum": coordinate_set.datum or None,
        "source": coordinate_set.source, "source_document_version": coordinate_set.source_document_version or None,
        "independence": coordinate_set.independence, "notes": coordinate_set.notes or None,
        "entered_by": (coordinate_set.entered_by.get_full_name() or coordinate_set.entered_by.username) if coordinate_set.entered_by_id else None,
        "entered_at": coordinate_set.entered_at.isoformat(),
    }


def _company_plan(request, company_id, survey_plan_id):
    membership = company_admin_required(request, company_id)
    if not membership:
        return None, None, JsonResponse({"detail": "Company administrator access is required for this company."}, status=403)
    plan = SurveyPlan.objects.select_related("parcel", "allocation").filter(pk=survey_plan_id, company=membership.company).first()
    if not plan:
        return None, None, JsonResponse({"detail": "Survey plan not found."}, status=404)
    return membership, plan, None


@require_http_methods(["GET", "POST"])
@login_required
def company_survey_plan_comparisons(request, company_id, survey_plan_id):
    membership, plan, error = _company_plan(request, company_id, survey_plan_id)
    if error:
        return error
    if request.method == "GET":
        comparisons = plan.parcel_comparisons.select_related("reviewed_by")
        coordinate_sets = plan.coordinate_sets.select_related("entered_by")
        return JsonResponse({"comparisons": [_comparison_data(item) for item in comparisons], "coordinate_sets": [_coordinate_set_data(item) for item in coordinate_sets]})
    payload = _payload(request)
    if payload is None:
        return JsonResponse({"detail": "Send a valid JSON request."}, status=400)
    def optional_tolerance(name):
        value = payload.get(name)
        if value in (None, ""):
            return None
        try:
            value = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"{name.replace('_', ' ').capitalize()} must be a number.")
        if not value > 0 or not value < 10_000:
            raise ValueError(f"{name.replace('_', ' ').capitalize()} must be greater than zero and below 10,000.")
        return value
    try:
        accuracy_tolerance_m = optional_tolerance("accuracy_tolerance_m")
        area_tolerance_percent = optional_tolerance("area_tolerance_percent")
    except ValueError as validation_error:
        return JsonResponse({"detail": str(validation_error)}, status=400)
    coordinate_set = None
    coordinate_set_id = payload.get("coordinate_set_id")
    if coordinate_set_id not in (None, ""):
        try:
            coordinate_set = plan.coordinate_sets.get(pk=int(coordinate_set_id))
        except (TypeError, ValueError, SurveyPlanCoordinateSet.DoesNotExist):
            return JsonResponse({"detail": "Choose a valid coordinate set belonging to this survey plan."}, status=400)
    else:
        coordinate_set = plan.coordinate_sets.order_by("-entered_at", "-pk").first()
    results = compare_survey_plan(plan, coordinate_set=coordinate_set, accuracy_tolerance_m=accuracy_tolerance_m, area_tolerance_percent=area_tolerance_percent)
    if not plan.parcel_id:
        return JsonResponse({"detail": "The survey plan must be associated with a parcel before it can be compared."}, status=400)
    comparison = SurveyParcelComparison.objects.create(
        survey_plan=plan, parcel=plan.parcel,
        survey_coordinate_set=coordinate_set,
        survey_plan_version=plan.checksum or plan.updated_at.isoformat(),
        parcel_geometry_version=plan.parcel.boundary_geometry_version,
        parameters={"accuracy_tolerance_m": accuracy_tolerance_m, "area_tolerance_percent": area_tolerance_percent},
        coordinate_provenance=results.get("coordinate_provenance", {}),
        results=results, result_status=results["status"],
    )
    log_event(actor=request.user, action="survey_plan.parcel_compared", company=membership.company, details={
        "survey_plan_id": str(plan.pk), "parcel_id": plan.parcel_id, "comparison_id": comparison.pk, "result_status": comparison.result_status,
    })
    return JsonResponse({"comparison": _comparison_data(comparison)}, status=201)


@require_POST
@login_required
def company_survey_plan_comparison_review(request, company_id, survey_plan_id, comparison_id):
    membership, plan, error = _company_plan(request, company_id, survey_plan_id)
    if error:
        return error
    comparison = plan.parcel_comparisons.select_related("reviewed_by").filter(pk=comparison_id).first()
    if not comparison:
        return JsonResponse({"detail": "Comparison not found."}, status=404)
    payload = _payload(request)
    if payload is None:
        return JsonResponse({"detail": "Send a valid JSON request."}, status=400)
    decision = str(payload.get("decision") or "")
    if decision not in SurveyParcelComparison.Decision.values:
        return JsonResponse({"detail": "Choose a valid comparison decision."}, status=400)
    notes = str(payload.get("notes") or "").strip()
    if not notes or len(notes) > 4000:
        return JsonResponse({"detail": "Provide review notes of up to 4,000 characters."}, status=400)
    comparison.decision = decision
    comparison.notes = notes
    comparison.reviewed_by = request.user
    comparison.reviewed_at = timezone.now()
    comparison.save(update_fields=("decision", "notes", "reviewed_by", "reviewed_at"))
    log_event(actor=request.user, action="survey_plan.comparison_reviewed", company=membership.company, details={
        "survey_plan_id": str(plan.pk), "parcel_id": plan.parcel_id, "comparison_id": comparison.pk, "decision": decision,
    })
    return JsonResponse({"comparison": _comparison_data(comparison)})


@require_POST
@login_required
def company_survey_plan_coordinates(request, company_id, survey_plan_id):
    """Store manually transcribed survey points; no OCR or CRS conversion occurs."""
    membership, plan, error = _company_plan(request, company_id, survey_plan_id)
    if error:
        return error
    payload = _payload(request)
    if payload is None:
        return JsonResponse({"detail": "Send a valid JSON request."}, status=400)
    crs_value = payload.get("coordinate_reference_system") or plan.coordinate_reference_system
    try:
        result = validate_boundary_points(payload.get("points"), crs_value, payload.get("datum") or plan.datum)
    except BoundaryValidationError as validation_error:
        return JsonResponse({"detail": str(validation_error)}, status=400)
    source = str(payload.get("source") or SurveyPlanCoordinateSet.Source.MANUAL_TRANSCRIPTION)
    independence = str(payload.get("independence") or SurveyPlanCoordinateSet.Independence.UNKNOWN)
    if source not in SurveyPlanCoordinateSet.Source.values or independence not in SurveyPlanCoordinateSet.Independence.values:
        return JsonResponse({"detail": "Choose valid coordinate provenance values."}, status=400)
    notes = str(payload.get("notes") or "").strip()
    if len(notes) > 4000:
        return JsonResponse({"detail": "Coordinate notes must be 4,000 characters or fewer."}, status=400)
    coordinate_set = SurveyPlanCoordinateSet.objects.create(
        survey_plan=plan, points=result["points"], geometry=result["geometry"],
        coordinate_reference_system=result["crs"], datum=result["datum"], source=source,
        source_document_version=str(payload.get("source_document_version") or plan.checksum or "")[:64],
        independence=independence, notes=notes, entered_by=request.user,
    )
    # Retained solely as a backwards-compatible current-coordinate projection.
    plan.survey_boundary_points = result["points"]
    plan.coordinate_reference_system = result["crs"]
    plan.datum = result["datum"]
    plan.save(update_fields=("survey_boundary_points", "coordinate_reference_system", "datum", "updated_at"))
    log_event(actor=request.user, action="survey_plan.coordinates_transcribed", company=membership.company, details={
        "survey_plan_id": str(plan.pk), "parcel_id": plan.parcel_id, "point_count": len(result["points"]), "crs": result["crs"],
    })
    return JsonResponse({"survey_plan": _survey_plan_data(plan), "coordinate_set": _coordinate_set_data(coordinate_set)}, status=201)


@require_POST
@login_required
def company_survey_plan_manual_review(request, company_id, survey_plan_id):
    """Record a document-only review when machine-readable coordinates are absent."""
    _membership, plan, error = _company_plan(request, company_id, survey_plan_id)
    if error:
        return error
    payload = _payload(request)
    if payload is None:
        return JsonResponse({"detail": "Send a valid JSON request."}, status=400)
    status = str(payload.get("status") or "")
    allowed = {
        SurveyPlan.VerificationStatus.UNDER_REVIEW, SurveyPlan.VerificationStatus.INSUFFICIENT_INFORMATION,
        SurveyPlan.VerificationStatus.REFERRED_TO_SURVEYOR, SurveyPlan.VerificationStatus.REJECTED,
    }
    if status not in allowed:
        return JsonResponse({"detail": "Choose a valid manual-review status."}, status=400)
    notes = str(payload.get("notes") or "").strip()
    if not notes or len(notes) > 4000:
        return JsonResponse({"detail": "Provide manual review notes of up to 4,000 characters."}, status=400)
    plan = record_verification_change(plan=plan, status=status, notes=notes, actor=request.user)
    return JsonResponse({"survey_plan": _survey_plan_data(plan)})


from apps.records.api_helpers import (
    _payload,
    _company_ids_for_user,
    _company_data,
    _estate_data,
    _estate_code,
    _estate_values,
    _company_estate,
    _master_plan_data,
    _layout_job_data,
    _survey_plan_data,
    _candidate_data,
    _allocation_data,
    _admin_membership_data,
    _invitation_data,
    _company_master_plan,
    _invitation_request_rate_limited,
)


@require_GET
@login_required
def recipient_survey_plan_detail(request, allocation_id, survey_plan_id):
    plan = SurveyPlan.objects.select_related(
        "allocation", "parcel", "estate", "uploaded_by"
    ).filter(
        pk=survey_plan_id,
        allocation_id=allocation_id,
        allocation__allottee=request.user,
        allocation__status=Allocation.Status.ACTIVE,
    ).first()
    if not plan:
        return JsonResponse({"detail": "Survey plan not found."}, status=404)
    data = _survey_plan_data(plan)
    data["download_path"] = (
        f"my-property/{allocation_id}/survey-plans/{plan.pk}/download"
        if plan.document else None
    )
    return JsonResponse({"survey_plan": data})


# Allow only the linked property holder to save a plan for their property
@require_POST
@login_required
def recipient_survey_plan_upload(request, allocation_id):
    allocation = Allocation.objects.select_related("parcel__estate__company").filter(
        pk=allocation_id,
        allottee=request.user,
        status=Allocation.Status.ACTIVE,
    ).first()
    if not allocation:
        return JsonResponse(
            {"detail": "You can only upload a survey plan for an active property linked to your account."},
            status=404,
        )
    try:
        plan, created = create_survey_plan(
            company=allocation.parcel.estate.company,
            allocation_id=allocation.pk,
            uploaded_file=request.FILES.get("document"),
            metadata=request.POST,
            user=request.user,
            recipient=request.user,
        )
    except SurveyPlanUploadError as error:
        return JsonResponse({"detail": str(error)}, status=400)
    except ValidationError as error:
        return JsonResponse({"detail": "; ".join(error.messages)}, status=400)
    if created:
        log_event(
            actor=request.user,
            action="survey_plan.uploaded_by_recipient",
            company=allocation.parcel.estate.company,
            details={"survey_plan_id": str(plan.pk), "allocation_id": allocation.pk, "parcel_id": allocation.parcel_id},
        )
        if plan.submitted_boundary_coordinates:
            log_event(
                actor=request.user,
                action="survey_plan.boundary_coordinates_submitted",
                company=allocation.parcel.estate.company,
                details={
                    "parcel_id": allocation.parcel_id,
                    "survey_plan_id": str(plan.pk),
                    "published_as_property_boundary": False,
                },
            )
    data = _survey_plan_data(plan)
    data["download_path"] = f"my-property/{allocation.pk}/survey-plans/{plan.pk}/download"
    return JsonResponse({"survey_plan": data, "duplicate": not created}, status=201 if created else 200)


@require_POST
@login_required
def company_survey_plan_upload(request, company_id, parcel_id):
    """Company staff upload an individual plan for a parcel's current/allotted record."""
    membership = company_admin_required(request, company_id)
    if not membership:
        return JsonResponse({"detail": "Company administrator access is required for this company."}, status=403)
    parcel = Parcel.objects.select_related("estate__company").filter(
        pk=parcel_id, estate__company=membership.company
    ).first()
    if not parcel:
        return JsonResponse({"detail": "Parcel not found in this company."}, status=404)
    allocation_id = request.POST.get("allocation_id")
    try:
        allocation_id = int(allocation_id) if allocation_id else None
    except (TypeError, ValueError):
        return JsonResponse({"detail": "Choose a valid allocation for this survey plan."}, status=400)
    if allocation_id is None:
        allocation = Allocation.objects.filter(parcel=parcel).exclude(status=Allocation.Status.REVOKED).order_by("-allocated_at").first()
        allocation_id = allocation.pk if allocation else None
    if allocation_id is None:
        return JsonResponse({"detail": "Choose an active parcel allocation before uploading its survey plan."}, status=400)
    if not Allocation.objects.filter(pk=allocation_id, parcel=parcel).exclude(status=Allocation.Status.REVOKED).exists():
        return JsonResponse({"detail": "The chosen allocation does not belong to this parcel or is revoked."}, status=400)
    try:
        plan, created = create_survey_plan(
            company=membership.company, allocation_id=allocation_id, uploaded_file=request.FILES.get("document"),
            metadata=request.POST, user=request.user,
        )
    except SurveyPlanUploadError as error:
        return JsonResponse({"detail": str(error)}, status=400)
    except ValidationError as error:
        return JsonResponse({"detail": "; ".join(error.messages)}, status=400)
    log_event(actor=request.user, action="survey_plan.uploaded_by_company", company=membership.company, details={"survey_plan_id": str(plan.pk), "parcel_id": parcel.pk, "allocation_id": allocation_id})
    data = _survey_plan_data(plan)
    data["download_path"] = f"companies/{company_id}/survey-plans/{plan.pk}/download"
    return JsonResponse({"survey_plan": data, "duplicate": not created}, status=201 if created else 200)

@require_GET
@login_required
def recipient_survey_plan_download(request, allocation_id, survey_plan_id):
    plan = SurveyPlan.objects.filter(
        pk=survey_plan_id,
        allocation_id=allocation_id,
        allocation__allottee=request.user,
        allocation__status=Allocation.Status.ACTIVE,
    ).first()
    if not plan or not plan.document:
        return JsonResponse({"detail": "Survey plan document not found."}, status=404)
    inline = request.GET.get("inline") == "1" and plan.file_format == "application/pdf"
    response = FileResponse(
        plan.document.open("rb"),
        as_attachment=not inline,
        filename=plan.original_filename or f"survey-plan-{plan.pk}.pdf",
        content_type=plan.file_format if inline else "application/octet-stream",
    )
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    if inline:
        response["Content-Security-Policy"] = "sandbox; default-src 'none'"
    return response


@require_GET
@login_required
def company_survey_plan_download(request, company_id, survey_plan_id):
    membership = company_admin_required(request, company_id)
    if not membership:
        return JsonResponse(
            {"detail": "Company administrator access is required for this company."},
            status=403,
        )
    plan = SurveyPlan.objects.filter(
        pk=survey_plan_id,
        company=membership.company,
    ).first()
    if not plan or not plan.document:
        return JsonResponse({"detail": "Survey plan document not found."}, status=404)
    inline = request.GET.get("inline") == "1" and plan.file_format == "application/pdf"
    response = FileResponse(
        plan.document.open("rb"),
        as_attachment=not inline,
        filename=plan.original_filename or f"survey-plan-{plan.pk}.pdf",
        content_type=plan.file_format if inline else "application/octet-stream",
    )
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    if inline:
        response["Content-Security-Policy"] = "sandbox; default-src 'none'"
    return response
