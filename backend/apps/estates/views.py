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


MAX_ESTATE_IMAGE_BYTES = 5 * 1024 * 1024


def _validate_estate_image(upload):
    """Accept a reasonably sized image and return it for storage."""
    if not upload:
        return None
    if not (upload.content_type or "").lower().startswith("image/"):
        raise ValidationError("Choose an image file for the estate picture.")
    if upload.size > MAX_ESTATE_IMAGE_BYTES:
        raise ValidationError("Estate images must be 5 MB or smaller.")
    return upload


from apps.records.api_helpers import (
    _payload,
    _company_ids_for_user,
    _company_data,
    _estate_data,
    _with_estate_counts,
    _estate_code,
    _estate_values,
    _company_estate,
    _parcel_data,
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
def estates(request):
    if is_platform_admin(request.user):
        queryset = Estate.objects.select_related("company", "created_by").all()
    elif CompanyMembership.objects.filter(user=request.user, is_active=True).exists():
        queryset = Estate.objects.select_related("company", "created_by").filter(
            company_id__in=_company_ids_for_user(request.user)
        )
    else:
        estate_ids = Estate.objects.filter(
            parcels__allocations__allottee=request.user,
            parcels__allocations__status=Allocation.Status.ACTIVE,
        ).values_list("id", flat=True)
        queryset = Estate.objects.select_related("company", "created_by").filter(
            id__in=estate_ids
        ).distinct()
    queryset = _with_estate_counts(queryset)
    return JsonResponse({"estates": [_estate_data(estate) for estate in queryset]})

@require_http_methods(["GET", "POST"])
@login_required
def company_estates(request, company_id):
    membership = company_admin_required(request, company_id)
    if not membership:
        return JsonResponse({"detail": "Company administrator access is required for this company."}, status=403)
    company = membership.company
    if request.method == "GET":
        queryset = _with_estate_counts(
            company.estates.select_related("company", "created_by")
        )
        search = request.GET.get("search", "").strip()
        status_value = request.GET.get("status", "").strip().lower()
        if search:
            queryset = queryset.filter(
                models.Q(name__icontains=search)
                | models.Q(address__icontains=search)
                | models.Q(state__icontains=search)
                | models.Q(local_government_area__icontains=search)
            )
        if status_value in Estate.Status.values:
            queryset = queryset.filter(status=status_value)
        return JsonResponse({"estates": [_estate_data(item) for item in queryset]})

    payload = _payload(request) if request.content_type == "application/json" else request.POST
    values, error = _estate_values(payload)
    if error:
        return JsonResponse({"detail": error}, status=400)
    if company.estates.filter(name__iexact=values["name"]).exists():
        return JsonResponse({"detail": "An estate with this name already exists for this company."}, status=409)
    try:
        image = _validate_estate_image(request.FILES.get("image"))
        estate = Estate.objects.create(
            company=company,
            code=_estate_code(company, values["name"]),
            created_by=request.user,
            image=image,
            **values,
        )
    except ValidationError as error:
        return JsonResponse({"detail": "; ".join(error.messages)}, status=400)
    log_event(actor=request.user, action="estate.created", company=company, details={"estate_id": estate.pk})
    return JsonResponse({"estate": _estate_data(estate)}, status=201)

@require_GET
@login_required
def company_estates_overview(request, company_id):
    membership = company_admin_required(request, company_id)
    if not membership:
        return JsonResponse({"detail": "Company administrator access is required for this company."}, status=403)
    estates = membership.company.estates
    parcels = Parcel.objects.filter(estate__company=membership.company)
    return JsonResponse({
        "total_estates": estates.count(),
        "active_estates": estates.filter(status=Estate.Status.ACTIVE).count(),
        "inactive_estates": estates.filter(status=Estate.Status.INACTIVE).count(),
        "archived_estates": estates.filter(status=Estate.Status.ARCHIVED).count(),
        "total_parcels": parcels.count(),
        "allocated_parcels": parcels.filter(status=Parcel.Status.ALLOCATED).count(),
    })

@require_http_methods(["GET", "PATCH", "POST"])
@login_required
def company_estate_detail(request, company_id, estate_id):
    membership = company_admin_required(request, company_id)
    if not membership:
        return JsonResponse({"detail": "Company administrator access is required for this company."}, status=403)
    estate = _company_estate(membership, estate_id)
    if not estate:
        return JsonResponse({"detail": "Estate not found."}, status=404)
    if request.method == "GET":
        return JsonResponse({"estate": _estate_data(estate)})

    payload = request.POST if request.method == "POST" else _payload(request)
    values, error = _estate_values(payload, existing=estate)
    if error:
        return JsonResponse({"detail": error}, status=400)
    duplicate = membership.company.estates.filter(name__iexact=values["name"]).exclude(pk=estate.pk).exists()
    if duplicate:
        return JsonResponse({"detail": "An estate with this name already exists for this company."}, status=409)
    remove_image = str(request.POST.get("remove_image", "")).lower() in {"1", "true", "yes", "on"}
    try:
        image = _validate_estate_image(request.FILES.get("image"))
    except ValidationError as error:
        return JsonResponse({"detail": "; ".join(error.messages)}, status=400)
    if remove_image and image:
        return JsonResponse({"detail": "Choose either a replacement image or remove the current image."}, status=400)

    for key, value in values.items():
        setattr(estate, key, value)
    previous_image = (estate.image.storage, estate.image.name) if estate.image else None
    if image:
        estate.image = image
    elif remove_image:
        estate.image = ""
    estate.code = _estate_code(membership.company, values["name"], exclude_id=estate.pk)
    estate.save()
    if previous_image and (image or remove_image):
        storage, filename = previous_image
        storage.delete(filename)
    log_event(actor=request.user, action="estate.updated", company=membership.company, details={"estate_id": estate.pk})
    return JsonResponse({"estate": _estate_data(estate)})

@require_POST
@login_required
def company_estate_status(request, company_id, estate_id, status):
    membership = company_admin_required(request, company_id)
    if not membership:
        return JsonResponse({"detail": "Company administrator access is required for this company."}, status=403)
    estate = _company_estate(membership, estate_id)
    if not estate:
        return JsonResponse({"detail": "Estate not found."}, status=404)
    if status not in Estate.Status.values:
        return JsonResponse({"detail": "Invalid estate status."}, status=400)
    estate.status = status
    estate.is_active = status == Estate.Status.ACTIVE
    estate.save(update_fields=("status", "is_active", "updated_at"))
    log_event(actor=request.user, action=f"estate.{status}", company=membership.company, details={"estate_id": estate.pk})
    return JsonResponse({"estate": _estate_data(estate)})


@require_GET
@login_required
def company_estate_map(request, company_id, estate_id):
    """Return a bounded page of verified parcel polygons for the company estate map.

    This deliberately uses individual parcel boundary records. Geometry is fetched
    only for verified WGS84 parcels, so unregistered/draft records never appear as
    positioned polygons and large estates do not load every boundary at once.
    """
    membership = company_admin_required(request, company_id)
    if not membership:
        return JsonResponse({"detail": "Company administrator access is required for this company."}, status=403)
    estate = _company_estate(membership, estate_id)
    if not estate:
        return JsonResponse({"detail": "Estate not found."}, status=404)

    def bounded_int(name, default, maximum):
        try:
            value = int(request.GET.get(name, default))
        except (TypeError, ValueError):
            value = default
        return max(0, min(value, maximum))

    limit = max(1, bounded_int("limit", 150, 250))
    offset = bounded_int("offset", 0, 100000)
    all_parcels = Parcel.objects.filter(estate=estate)
    search = request.GET.get("search", "").strip()
    allocation_status = request.GET.get("allocation_status", "").strip().lower()
    boundary_status = request.GET.get("boundary_status", "").strip().lower()
    property_type = request.GET.get("property_type", "").strip()
    if search:
        all_parcels = all_parcels.filter(models.Q(plot_number__icontains=search) | models.Q(block__icontains=search))
    if allocation_status in Parcel.Status.values:
        all_parcels = all_parcels.filter(status=allocation_status)
    if boundary_status in Parcel.BoundaryStatus.values:
        all_parcels = all_parcels.filter(boundary_status=boundary_status)
    elif boundary_status == "unverified":
        all_parcels = all_parcels.exclude(boundary_status=Parcel.BoundaryStatus.VERIFIED)
    if property_type:
        all_parcels = all_parcels.filter(property_type__iexact=property_type)

    estate_parcels = Parcel.objects.filter(estate=estate)
    legacy_verified = models.Q(
        boundary_status=Parcel.BoundaryStatus.NOT_REGISTERED,
        boundary_verification_status="verified",
        boundary_coordinate_reference_system="EPSG:4326",
    )
    stats = {
        "total_parcels": estate_parcels.count(),
        "available_parcels": estate_parcels.filter(status=Parcel.Status.AVAILABLE).count(),
        "reserved_parcels": estate_parcels.filter(status=Parcel.Status.RESERVED).count(),
        "allocated_parcels": estate_parcels.filter(status=Parcel.Status.ALLOCATED).count(),
        "inactive_parcels": estate_parcels.filter(status=Parcel.Status.ARCHIVED).count(),
        "registered_boundaries": estate_parcels.exclude(boundary_status=Parcel.BoundaryStatus.NOT_REGISTERED).count() + estate_parcels.filter(legacy_verified).count(),
        "verified_boundaries": estate_parcels.filter(models.Q(boundary_status=Parcel.BoundaryStatus.VERIFIED) | legacy_verified).count(),
        "awaiting_boundary_review": estate_parcels.filter(boundary_status__in=(Parcel.BoundaryStatus.PENDING_REVIEW, Parcel.BoundaryStatus.UNDER_REVIEW)).count(),
        "disputed_boundaries": estate_parcels.filter(boundary_status=Parcel.BoundaryStatus.DISPUTED).count(),
        "missing_geometry": estate_parcels.filter(boundary_status=Parcel.BoundaryStatus.NOT_REGISTERED).count(),
    }
    # Prefetching an allocation is bounded to the requested page. Recipient data is
    # available only inside the authenticated company's workspace.
    page = all_parcels.select_related("estate").prefetch_related(
        models.Prefetch("allocations", queryset=Allocation.objects.select_related("allottee").exclude(status=Allocation.Status.REVOKED).order_by("-allocated_at"), to_attr="map_allocations"),
        models.Prefetch("survey_plans", queryset=SurveyPlan.objects.order_by("-uploaded_at"), to_attr="map_survey_plans"),
    ).order_by("plot_number", "pk")[offset:offset + limit]
    parcels = []
    for parcel in page:
        # Legacy WGS84 verified records may pre-date boundary_geometry.
        geometry = parcel.boundary_geometry if isinstance(parcel.boundary_geometry, dict) else {}
        if not geometry and parcel.boundary_verification_status == "verified" and parcel.boundary_coordinate_reference_system == "EPSG:4326" and len(parcel.boundary_coordinates) >= 3:
            coordinates = parcel.boundary_coordinates + [parcel.boundary_coordinates[0]]
            geometry = {"type": "Polygon", "coordinates": [coordinates]}
        verified = parcel.boundary_status == Parcel.BoundaryStatus.VERIFIED or (
            parcel.boundary_status == Parcel.BoundaryStatus.NOT_REGISTERED and parcel.boundary_verification_status == "verified"
        )
        is_mappable = (
            verified
            and parcel.boundary_coordinate_reference_system == "EPSG:4326"
            and geometry.get("type") == "Polygon"
        )
        allocation = parcel.map_allocations[0] if parcel.map_allocations else None
        plan = parcel.map_survey_plans[0] if parcel.map_survey_plans else None
        parcels.append({
            "id": parcel.pk, "plot_number": parcel.plot_number, "block": parcel.block or None,
            "property_type": parcel.property_type or None, "area_sqm": str(parcel.area_sqm) if parcel.area_sqm is not None else None,
            "allocation_status": parcel.status, "boundary_status": ("verified" if verified and parcel.boundary_status == Parcel.BoundaryStatus.NOT_REGISTERED else parcel.boundary_status),
            "boundary_registered": parcel.boundary_status != Parcel.BoundaryStatus.NOT_REGISTERED or verified,
            "boundary_verification_status": parcel.boundary_verification_status,
            "geometry": geometry if is_mappable else None,
            "recipient": ({"name": allocation.recipient_name, "email": allocation.recipient_email} if allocation else None),
            "survey_plan": ({"id": str(plan.pk), "number": plan.survey_plan_number or plan.name} if plan else None),
        })
    return JsonResponse({
        "estate": {"id": estate.pk, "name": estate.name}, "stats": stats, "parcels": parcels,
        "pagination": {"limit": limit, "offset": offset, "returned": len(parcels), "total": all_parcels.count()},
        "property_types": list(estate_parcels.exclude(property_type="").values_list("property_type", flat=True).distinct().order_by("property_type")),
    })
