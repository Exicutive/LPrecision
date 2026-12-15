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
from django.db import IntegrityError, models, transaction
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
from apps.survey_plans.models import SurveyPlan
from apps.allocations.services import (
    create_allocation_invitation,
    schedule_allocation_invitation_delivery,
)
from apps.companies.notifications import (
    NOTIFICATION_TYPES,
    schedule_company_notification,
)
from apps.platform_admin.permissions import (
    company_admin_required,
    is_platform_admin,
    log_event,
    platform_admin_required,
)
from apps.survey_plans.services import (
    SurveyPlanUploadError,
    WGS84_COORDINATE_REFERENCE_SYSTEM,
    validate_boundary_coordinates,
)
from apps.master_layouts.services import (
    LayoutUploadError, MasterLayoutProcessingService, MasterLayoutUploadService, ParcelGenerationService,
)
from apps.survey_plans.services import (
    SurveyPlanUploadError,
    create_survey_plan,
    record_verification_change,
    validate_survey_plan_metadata,
)
from apps.accounts.models import VerifiedEmail


User = get_user_model()


PLOT_TYPES = {"Residential", "Commercial", "Corner Piece", "Mixed Use", "Other"}


from apps.records.api_helpers import (
    _payload,
    _company_ids_for_user,
    _company_data,
    _estate_data,
    _estate_code,
    _estate_values,
    _company_estate,
    _parcel_data,
    _resident_parcel_data,
    _property_passport_data,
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
def parcels(request):
    queryset = Parcel.objects.select_related("estate")
    if is_platform_admin(request.user):
        estate_id = request.GET.get("estate")
        if estate_id:
            queryset = queryset.filter(estate_id=estate_id)
    elif CompanyMembership.objects.filter(user=request.user, is_active=True).exists():
        queryset = queryset.filter(estate__company_id__in=_company_ids_for_user(request.user))
    else:
        queryset = queryset.filter(
            allocations__allottee=request.user,
            allocations__status=Allocation.Status.ACTIVE,
        )
        return JsonResponse({"parcels": [_resident_parcel_data(parcel) for parcel in queryset]})
    return JsonResponse({
        "parcels": [_parcel_data(parcel, include_estate_counts=False) for parcel in queryset]
    })

@require_http_methods(["GET", "POST"])
@login_required
def company_parcels(request, company_id):
    membership = company_admin_required(request, company_id)
    if not membership:
        return JsonResponse({"detail": "Company administrator access is required for this company."}, status=403)
    queryset = Parcel.objects.select_related("estate").filter(estate__company=membership.company)
    if request.method == "GET":
        return JsonResponse({
            "parcels": [_parcel_data(item, include_estate_counts=False) for item in queryset]
        })
    payload = _payload(request) or {}
    estate_id = payload.get("estate_id")
    estate = membership.company.estates.filter(pk=estate_id).first()
    name = str(payload.get("name", "")).strip()
    plot_number = str(payload.get("plot_number", "")).strip()
    if not estate or not name or not plot_number:
        return JsonResponse({"detail": "Estate, parcel name, and plot reference are required."}, status=400)
    if Parcel.objects.filter(estate=estate, plot_number=plot_number).exists():
        return JsonResponse({"detail": "This plot number already exists in the estate."}, status=400)
    area = payload.get("area_sqm")
    try:
        area = Decimal(str(area)) if area not in (None, "") else None
    except (InvalidOperation, ValueError):
        return JsonResponse({"detail": "Area must be a number."}, status=400)
    if area is not None and (not area.is_finite() or area < 0):
        return JsonResponse({"detail": "Area must be a finite number greater than or equal to zero."}, status=400)
    property_type = str(payload.get("property_type", "")).strip()
    plot_details = str(payload.get("plot_details", "")).strip()
    special_requests = str(payload.get("special_requests", "")).strip()
    features = payload.get("features", [])
    if (
        len(name) > 200
        or property_type not in PLOT_TYPES
        or not plot_details
        or len(plot_details) > 4000
        or len(special_requests) > 2000
        or not isinstance(features, list)
        or not all(
        isinstance(feature, str) for feature in features
        )
    ):
        return JsonResponse(
            {"detail": "Choose a valid plot type and provide plot details. Parcel name, plot details, or special requests may be too long, or features are invalid."},
            status=400,
        )
    parcel = Parcel.objects.create(
        estate=estate, name=name, plot_number=plot_number, block=str(payload.get("block", "")).strip(),
        area_sqm=area, property_type=property_type, plot_details=plot_details,
        special_requests=special_requests, features=features,
        survey_reference=str(payload.get("survey_reference", "")).strip(),
        boundary_coordinates=payload.get("boundary_coordinates", []),
    )
    log_event(actor=request.user, action="parcel.created", company=membership.company, details={"parcel_id": parcel.pk})
    return JsonResponse({"parcel": _parcel_data(parcel)}, status=201)


@require_GET
@login_required
def company_parcel_passport(request, company_id, parcel_id):
    membership = company_admin_required(request, company_id)
    if not membership:
        return JsonResponse(
            {"detail": "Company administrator access is required for this company."},
            status=403,
        )
    parcel = Parcel.objects.select_related("estate__company").filter(
        pk=parcel_id,
        estate__company=membership.company,
    ).first()
    if not parcel:
        return JsonResponse({"detail": "Parcel not found in this company."}, status=404)
    return JsonResponse({"passport": _property_passport_data(parcel)})


@require_POST
@login_required
def company_parcel_boundary(request, company_id, parcel_id):
    membership = company_admin_required(request, company_id)
    if not membership:
        return JsonResponse({"detail": "Company administrator access is required for this company."}, status=403)
    parcel = Parcel.objects.select_related("estate__company").filter(
        pk=parcel_id,
        estate__company=membership.company,
    ).first()
    if not parcel:
        return JsonResponse({"detail": "Parcel not found in this company."}, status=404)
    payload = _payload(request)
    if payload is None:
        return JsonResponse({"detail": "Send a valid JSON request."}, status=400)
    if payload.get("confirm_verified") is not True:
        return JsonResponse({"detail": "Confirm that the coordinates have been checked against the property's survey record."}, status=400)
    notes = payload.get("verification_notes")
    if not isinstance(notes, str) or not notes.strip() or len(notes.strip()) > 2000:
        return JsonResponse({"detail": "Provide verification notes of up to 2,000 characters."}, status=400)
    try:
        coordinates = validate_boundary_coordinates(
            payload.get("boundary_coordinates"),
            payload.get("coordinate_reference_system"),
        )
    except SurveyPlanUploadError as error:
        return JsonResponse({"detail": str(error)}, status=400)
    if not coordinates:
        return JsonResponse({"detail": "A verified boundary must contain a valid polygon."}, status=400)
    parcel.boundary_coordinates = coordinates
    parcel.boundary_coordinate_reference_system = WGS84_COORDINATE_REFERENCE_SYSTEM
    parcel.boundary_verification_status = "verified"
    parcel.boundary_verification_notes = notes.strip()
    parcel.boundary_verified_by = request.user
    parcel.boundary_verified_at = timezone.now()
    parcel.perimeter_m = None
    parcel.save(update_fields=(
        "boundary_coordinates",
        "boundary_coordinate_reference_system",
        "boundary_verification_status",
        "boundary_verification_notes",
        "boundary_verified_by",
        "boundary_verified_at",
        "perimeter_m",
        "updated_at",
    ))
    log_event(
        actor=request.user,
        action="parcel.boundary_verified",
        company=membership.company,
        details={
            "parcel_id": parcel.pk,
            "vertex_count": len(coordinates),
            "verification_notes": notes.strip(),
        },
    )
    return JsonResponse({"parcel": _parcel_data(parcel)})
