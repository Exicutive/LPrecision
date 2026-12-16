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
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.core.mail import send_mail
from django.db import IntegrityError, models, transaction
from django.db.models import Prefetch
from django.http import FileResponse, JsonResponse
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.http import require_GET, require_POST, require_http_methods

from apps.allocations.models import Allocation, AllocationInvitation, PropertyInvitation
from apps.accounts.models import AuthRateLimit
from apps.companies.models import Company, CompanyAdminInvitation, CompanyMembership
from apps.estates.models import Estate
from apps.master_layouts.models import (
    EstateMasterPlan,
    ExtractedParcelCandidate,
    MasterLayoutProcessingJob,
)
from apps.parcels.models import Parcel
from apps.platform_admin.models import PlatformAuditEvent, PlatformSetting
from apps.survey_plans.models import SurveyPlan, SurveyPlanVerificationEvent
from apps.survey_plans.services import SurveyPlanUploadError, validate_boundary_coordinates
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


def _payload(request):
    try:
        value = json.loads(request.body)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None

def _company_ids_for_user(user):
    return CompanyMembership.objects.filter(
        user=user,
        role=CompanyMembership.Role.COMPANY_ADMIN,
        is_active=True,
        company__status=Company.Status.ACTIVE,
    ).values_list("company_id", flat=True)

def _company_data(company):
    administrator = company.memberships.filter(
        role=CompanyMembership.Role.COMPANY_ADMIN, is_active=True
    ).select_related("user").first()
    pending_invitation = company.admin_invitations.filter(
        status=CompanyAdminInvitation.Status.PENDING
    ).first()
    return {
        "id": company.pk,
        "name": company.name,
        "code": company.code,
        "legal_name": company.legal_name,
        "email": company.email,
        "contact_person": company.contact_person,
        "phone": company.phone,
        "registration_number": company.registration_number,
        "office_address": company.office_address,
        "logo_url": company.logo.url if company.logo else None,
        "status": company.status,
        "setup_status": company.setup_status,
        "settings": company.settings,
        "estate_count": company.estates.count(),
        "member_count": company.memberships.filter(is_active=True).count(),
        "administrator_email": administrator.user.email if administrator else None,
        "pending_admin_email": pending_invitation.email if pending_invitation else None,
        "created_at": company.created_at.isoformat(),
    }

def _estate_data(estate, *, include_counts=True):
    data = {
        "id": estate.pk,
        "public_id": str(estate.public_id),
        "name": estate.name,
        "company_name": estate.company.name,
        "code": estate.code,
        "state": estate.state,
        "local_government_area": estate.local_government_area,
        "address": estate.address,
        "description": estate.description,
        "image": estate.image.url if estate.image else None,
        "status": estate.status,
        "is_active": estate.is_active,
        "created_by": (
            estate.created_by.get_full_name() or estate.created_by.username
            if estate.created_by_id else None
        ),
        "created_at": estate.created_at.isoformat(),
        "updated_at": estate.updated_at.isoformat(),
        "company_id": estate.company_id,
    }
    if include_counts:
        if hasattr(estate, "parcel_count"):
            data.update({
                "parcel_count": estate.parcel_count,
                "allocated_parcel_count": estate.allocated_parcel_count,
                "available_parcel_count": estate.available_parcel_count,
                "survey_plan_count": estate.survey_plan_count,
            })
        else:
            parcels = estate.parcels
            parcel_count = parcels.count()
            allocated_count = parcels.filter(status=Parcel.Status.ALLOCATED).count()
            data.update({
                "parcel_count": parcel_count,
                "allocated_parcel_count": allocated_count,
                "available_parcel_count": parcels.filter(status=Parcel.Status.AVAILABLE).count(),
                "survey_plan_count": estate.survey_plans.count(),
            })
    return data

def _with_estate_counts(queryset):
    return queryset.annotate(
        parcel_count=models.Count("parcels", distinct=True),
        allocated_parcel_count=models.Count(
            "parcels",
            filter=models.Q(parcels__status=Parcel.Status.ALLOCATED),
            distinct=True,
        ),
        available_parcel_count=models.Count(
            "parcels",
            filter=models.Q(parcels__status=Parcel.Status.AVAILABLE),
            distinct=True,
        ),
        survey_plan_count=models.Count("survey_plans", distinct=True),
    )

def _estate_code(company, name, *, exclude_id=None):
    """Generate a stable, global-safe code without accepting it from a client."""
    base = slugify(f"{company.code}-{name}")[:35] or f"estate-{company.pk}"
    candidate = base
    suffix = 2
    queryset = Estate.objects.all()
    if exclude_id:
        queryset = queryset.exclude(pk=exclude_id)
    while queryset.filter(code__iexact=candidate).exists():
        label = f"-{suffix}"
        candidate = f"{base[:40 - len(label)]}{label}"
        suffix += 1
    return candidate

def _estate_values(payload, *, existing=None):
    """Validate editable estate fields; company ownership is deliberately absent."""
    payload = payload or {}
    values = {}
    for key in ("name", "address", "state", "local_government_area", "description"):
        if key in payload:
            values[key] = str(payload.get(key, "")).strip()
        elif existing is not None:
            values[key] = getattr(existing, key)

    required = {"name": "Estate name", "address": "Estate address", "state": "State", "local_government_area": "Local Government Area"}
    missing = [label for key, label in required.items() if not values.get(key)]
    if missing:
        return None, f"{', '.join(missing)} {'is' if len(missing) == 1 else 'are'} required."
    return values, None

def _company_estate(membership, estate_id):
    """Never retrieve an estate outside the authenticated membership's company."""
    return membership.company.estates.select_related("created_by").filter(pk=estate_id).first()

def _parcel_data(parcel, *, include_estate_counts=True):
    return {
        "id": parcel.pk,
        "public_id": str(parcel.public_id),
        "estate": _estate_data(parcel.estate, include_counts=include_estate_counts),
        "name": parcel.name,
        "plot_number": parcel.plot_number,
        "block": parcel.block,
        "area_sqm": str(parcel.area_sqm) if parcel.area_sqm is not None else None,
        "property_type": parcel.property_type,
        "plot_details": parcel.plot_details,
        "special_requests": parcel.special_requests,
        "features": parcel.features,
        "status": parcel.status,
        "survey_reference": parcel.survey_reference,
        "boundary_coordinates": parcel.boundary_coordinates,
        "boundary_coordinate_reference_system": parcel.boundary_coordinate_reference_system,
        "boundary_verification_status": parcel.boundary_verification_status,
        "boundary_verification_notes": parcel.boundary_verification_notes,
        "boundary_verified_at": parcel.boundary_verified_at.isoformat() if parcel.boundary_verified_at else None,
        "boundary_status": parcel.boundary_status,
        "boundary_registration_method": parcel.boundary_registration_method or None,
        "boundary_datum": parcel.boundary_datum or None,
        "boundary_points": parcel.boundary_points,
        "boundary_geometry": parcel.boundary_geometry,
        "boundary_registered_at": parcel.boundary_registered_at.isoformat() if parcel.boundary_registered_at else None,
        "boundary_calculated_area_sqm": str(parcel.boundary_calculated_area_sqm) if parcel.boundary_calculated_area_sqm is not None else None,
        "boundary_validation_warnings": parcel.boundary_validation_warnings,
        "boundary_geometry_version": parcel.boundary_geometry_version,
        "perimeter_m": str(parcel.perimeter_m) if parcel.perimeter_m is not None else None,
        "source_master_plan_id": str(parcel.source_master_plan_id) if parcel.source_master_plan_id else None,
        "extraction_status": parcel.extraction_status,
        "updated_at": parcel.updated_at.isoformat(),
    }


def _resident_parcel_data(parcel):
    data = _parcel_data(parcel, include_estate_counts=False)
    effective_status = parcel.boundary_status
    # Preserve visibility of boundaries registered by the pre-versioning workflow.
    if effective_status == "not_registered" and parcel.boundary_coordinates:
        effective_status = "verified" if parcel.boundary_verification_status == "verified" else "draft"
    data["boundary_registered"] = effective_status != "not_registered"
    coordinates = []
    if effective_status == "verified" and parcel.boundary_coordinate_reference_system == "EPSG:4326":
        try:
            coordinates = validate_boundary_coordinates(
                parcel.boundary_coordinates,
                parcel.boundary_coordinate_reference_system,
            )
        except SurveyPlanUploadError:
            coordinates = []
    data["boundary_coordinates"] = coordinates
    data["original_boundary_coordinates"] = coordinates
    data.pop("boundary_verification_notes", None)
    data.pop("boundary_points", None)
    data.pop("boundary_geometry", None)
    data["boundary_verified"] = bool(coordinates)
    if not coordinates:
        data["boundary_verification_status"] = "unverified"
        data["boundary_verified_at"] = None
    return data


def _master_plan_data(plan):
    candidates = plan.parcel_candidates
    return {
        "id": str(plan.pk),
        "estate_id": plan.estate_id,
        "version": plan.version,
        "original_filename": plan.original_filename,
        "file_format": plan.file_format,
        "file_size": plan.file_size,
        "uploaded_by": plan.uploaded_by.get_full_name() or plan.uploaded_by.username,
        "uploaded_at": plan.uploaded_at.isoformat(),
        "processing_status": plan.processing_status,
        "processing_started_at": plan.processing_started_at.isoformat() if plan.processing_started_at else None,
        "processing_completed_at": plan.processing_completed_at.isoformat() if plan.processing_completed_at else None,
        "processing_error": plan.processing_error or None,
        "coordinate_reference_system": plan.coordinate_reference_system or None,
        "processing_metadata": plan.processing_metadata,
        "is_current": plan.is_current,
        "candidate_count": candidates.count(),
        "approved_candidate_count": candidates.filter(status=ExtractedParcelCandidate.Status.APPROVED).count(),
    }

def _layout_job_data(job):
    return {
        "id": str(job.pk),
        "status": job.status,
        "stage": job.stage,
        "attempt": job.attempt,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "completed_at": job.completed_at.isoformat() if job.completed_at else None,
        "error": job.error or None,
        "metadata": job.metadata,
    }

def _survey_plan_data(plan):
    data = {
        "id": str(plan.pk),
        "company_id": plan.company_id,
        "estate_id": plan.estate_id,
        "parcel_id": plan.parcel_id,
        "allocation_id": plan.allocation_id,
        "name": plan.name,
        "reference": plan.reference,
        "survey_plan_number": plan.survey_plan_number,
        "surveyor_full_name": plan.surveyor_full_name,
        "surveyor_registration_number": plan.surveyor_registration_number,
        "survey_date": plan.survey_date.isoformat() if plan.survey_date else None,
        "state": plan.state,
        "local_government_area": plan.local_government_area,
        "location_description": plan.location_description,
        "stated_area": str(plan.stated_area) if plan.stated_area is not None else None,
        "area_unit": plan.area_unit,
        "coordinate_reference_system": plan.coordinate_reference_system,
        "datum": plan.datum,
        "submitted_boundary_coordinates": plan.submitted_boundary_coordinates,
        "survey_boundary_points": plan.survey_boundary_points,
        "original_filename": plan.original_filename,
        "file_size": plan.file_size,
        "has_document": bool(plan.document),
        "verification_status": plan.verification_status,
        "verification_notes": plan.verification_notes,
        "verified_at": plan.verified_at.isoformat() if plan.verified_at else None,
        "uploaded_by": plan.uploaded_by.get_full_name() or plan.uploaded_by.username,
        "uploaded_at": plan.uploaded_at.isoformat(),
        "download_path": None,
    }
    return data

def _candidate_data(candidate):
    return {
        "id": str(candidate.pk),
        "plot_number": candidate.plot_number or None,
        "block": candidate.block or None,
        "area_sqm": str(candidate.area_sqm) if candidate.area_sqm is not None else None,
        "perimeter_m": str(candidate.perimeter_m) if candidate.perimeter_m is not None else None,
        "boundary_coordinates": candidate.boundary_coordinates,
        "original_boundary_coordinates": candidate.original_boundary_coordinates,
        "status": candidate.status,
        "validation_warnings": candidate.validation_warnings,
        "published_parcel_id": candidate.published_parcel_id,
        "created_at": candidate.created_at.isoformat(),
    }

def _prefetch_allocation_details(queryset):
    return queryset.prefetch_related(
        Prefetch(
            "invitations",
            queryset=AllocationInvitation.objects.order_by("-created_at"),
            to_attr="_loaded_invitations",
        ),
        Prefetch(
            "survey_plans",
            queryset=SurveyPlan.objects.select_related("uploaded_by"),
            to_attr="_loaded_survey_plans",
        ),
    )

def _allocation_data(allocation, *, include_delivery_error=False, recipient_view=False):
    invitations = getattr(allocation, "_loaded_invitations", None)
    invitation = invitations[0] if invitations is not None and invitations else (
        None if invitations is not None else allocation.invitations.first()
    )
    survey_plans = []
    plans = getattr(allocation, "_loaded_survey_plans", None)
    if plans is None:
        plans = allocation.survey_plans.all()
    for plan in plans:
        survey_plan = _survey_plan_data(plan)
        if recipient_view:
            survey_plan["download_path"] = (
                f"my-property/{allocation.pk}/survey-plans/{plan.pk}/download"
                if plan.document and allocation.status == Allocation.Status.ACTIVE else None
            )
        survey_plans.append(survey_plan)
    parcel = (
        _resident_parcel_data(allocation.parcel)
        if recipient_view
        else _parcel_data(allocation.parcel, include_estate_counts=False)
    )
    return {
        "id": allocation.pk,
        "reference": allocation.reference,
        "status": allocation.status,
        "allocated_at": allocation.allocated_at.isoformat(),
        "parcel": parcel,
        "recipient_name": allocation.recipient_name,
        "recipient_email": allocation.recipient_email,
        "allottee": ({
            "id": allocation.allottee_id,
            "full_name": allocation.allottee.get_full_name() or allocation.allottee.username,
            "email": allocation.allottee.email,
        } if allocation.allottee_id else None),
        "survey_plans": survey_plans,
        "invitation": ({
            "id": str(invitation.pk),
            "status": invitation.status,
            "expires_at": invitation.expires_at.isoformat(),
            "sent_at": invitation.sent_at.isoformat() if invitation.sent_at else None,
            "accepted_at": invitation.accepted_at.isoformat() if invitation.accepted_at else None,
            "failure_reason": (invitation.failure_reason or None) if include_delivery_error else None,
        } if invitation else None),
    }

def _property_passport_data(parcel, *, selected_allocation=None, recipient=None):
    recipient_view = recipient is not None
    allocations = Allocation.objects.filter(parcel=parcel).select_related("allottee")
    if recipient_view:
        allocations = allocations.filter(allottee=recipient)
    allocations = list(allocations.order_by("allocated_at", "pk"))
    allocation_ids = [allocation.pk for allocation in allocations]
    if selected_allocation is None and not recipient and allocations:
        selected_allocation = next(
            (
                item for item in reversed(allocations)
                if item.status in (Allocation.Status.PENDING, Allocation.Status.ACTIVE)
            ),
            None,
        )

    plans = SurveyPlan.objects.filter(parcel=parcel).select_related(
        "uploaded_by", "verified_by", "allocation"
    )
    if recipient_view:
        plans = plans.filter(allocation_id__in=allocation_ids)
    else:
        plans = plans.filter(company_id=parcel.estate.company_id)
    plans = list(plans.order_by("-uploaded_at"))
    plan_ids = [plan.pk for plan in plans]
    verification_events = SurveyPlanVerificationEvent.objects.filter(
        survey_plan_id__in=plan_ids
    ).select_related("actor").order_by("-created_at")
    verification_by_plan = {}
    timeline = []
    for event in verification_events:
        actor_name = (
            event.actor.get_full_name() or event.actor.username
            if event.actor_id else None
        )
        item = {
            "category": "survey_verification",
            "title": f"Survey plan {event.new_status.replace('_', ' ')}",
            "date": event.created_at.isoformat(),
            "actor": actor_name,
            "notes": event.notes or None,
            "_created_at": event.created_at,
        }
        verification_by_plan.setdefault(str(event.survey_plan_id), []).append({
            "previous_status": event.previous_status or None,
            "new_status": event.new_status,
            "notes": event.notes or None,
            "actor": actor_name,
            "created_at": event.created_at.isoformat(),
        })
        timeline.append(item)

    survey_plans = []
    for plan in plans:
        data = _survey_plan_data(plan)
        if plan.document:
            if recipient_view:
                data["download_path"] = (
                    f"my-property/{plan.allocation_id}/survey-plans/{plan.pk}/download"
                    if plan.allocation_id
                    and plan.allocation.status == Allocation.Status.ACTIVE
                    else None
                )
            else:
                data["download_path"] = (
                    f"companies/{parcel.estate.company_id}/survey-plans/{plan.pk}/download"
                )
        data["verification_history"] = verification_by_plan.get(str(plan.pk), [])
        survey_plans.append(data)

    allocation_history = []
    for allocation in allocations:
        allocation_history.append({
            "id": allocation.pk,
            "reference": allocation.reference,
            "recipient_name": allocation.recipient_name,
            "recipient_email": None if recipient_view else allocation.recipient_email,
            "status": allocation.status,
            "allocated_at": allocation.allocated_at.isoformat(),
            "updated_at": allocation.updated_at.isoformat(),
        })

    parcel_data = (
        _resident_parcel_data(parcel)
        if recipient_view
        else _parcel_data(parcel, include_estate_counts=False)
    )
    boundary_coordinates = parcel_data["boundary_coordinates"]
    verified_parcel_data = _resident_parcel_data(parcel)
    map_coordinates = verified_parcel_data["boundary_coordinates"]
    company = parcel.estate.company

    related_events = (
        models.Q(details__parcel_id=parcel.pk)
        | models.Q(details__parcel_id=str(parcel.pk))
        | models.Q(details__allocation_id__in=allocation_ids)
        | models.Q(details__survey_plan_id__in=[str(plan_id) for plan_id in plan_ids])
    )
    if recipient_view:
        parcel_level_events = models.Q(
            action__in=("parcel.created", "parcel.updated", "parcel.boundary_verified")
        ) & (
            models.Q(details__parcel_id=parcel.pk)
            | models.Q(details__parcel_id=str(parcel.pk))
        )
        related_events = (
            parcel_level_events
            | models.Q(details__allocation_id__in=allocation_ids)
            | models.Q(details__survey_plan_id__in=[str(plan_id) for plan_id in plan_ids])
        )
    audit_labels = {
        "parcel.created": "Parcel registered",
        "parcel.updated": "Parcel information updated",
        "parcel.allocated": "Parcel allocated",
        "allocation.revoked": "Allocation revoked",
        "allocation_invitation.created": "Allocation invitation issued",
        "allocation_invitation.delivered": "Allocation invitation delivered",
        "allocation_invitation.accepted": "Allocation linked to recipient",
        "allocation_invitation.resent": "Allocation invitation resent",
        "survey_plan.uploaded_by_recipient": "Survey plan uploaded",
        "survey_plan.boundary_coordinates_submitted": "Boundary coordinates submitted for review",
        "parcel.boundary_verified": "Boundary marked verified by company administrator",
    }
    audit_events = PlatformAuditEvent.objects.filter(
        company_id=company.pk
    ).filter(related_events).select_related("actor").order_by("-created_at")
    for event in audit_events:
        actor_name = (
            event.actor.get_full_name() or event.actor.username
            if event.actor_id else None
        )
        timeline.append({
            "category": "administrative",
            "title": audit_labels.get(
                event.action,
                event.action.replace(".", " · ").replace("_", " ").capitalize(),
            ),
            "date": event.created_at.isoformat(),
            "actor": actor_name,
            "notes": (
                event.details.get("verification_notes")
                if event.action == "parcel.boundary_verified" and not recipient_view
                else None
            ),
            "_created_at": event.created_at,
        })
    timeline.sort(key=lambda entry: entry["_created_at"], reverse=True)
    for entry in timeline:
        entry.pop("_created_at")

    legacy_boundary = parcel.boundary_status == "not_registered"
    effective_status = parcel.boundary_status
    if legacy_boundary and parcel.boundary_coordinates:
        effective_status = "verified" if parcel.boundary_verification_status == "verified" else "draft"
    boundary = {
        # Existing records pre-date the workflow status. Preserve their public API
        # values while using the richer statuses for newly registered boundaries.
        "registration_status": "registered" if legacy_boundary and parcel.boundary_coordinates else effective_status,
        "verification_status": parcel_data["boundary_verification_status"] if legacy_boundary else effective_status,
        "coordinate_reference_system": parcel.boundary_coordinate_reference_system or None,
        "datum": parcel.boundary_datum or None,
        "registration_method": parcel.boundary_registration_method or None,
        "registered_at": parcel.boundary_registered_at.isoformat() if parcel.boundary_registered_at else None,
        "calculated_area_sqm": str(parcel.boundary_calculated_area_sqm) if parcel.boundary_calculated_area_sqm is not None else None,
        "validation_warnings": parcel.boundary_validation_warnings,
        "geometry_version": parcel.boundary_geometry_version,
        "point_count": len(parcel.boundary_points),
        "points": [] if recipient_view else parcel.boundary_points,
        "coordinates": boundary_coordinates,
        "map_coordinates": map_coordinates,
        "map_available": bool(map_coordinates),
        "verified_at": parcel.boundary_verified_at.isoformat() if parcel.boundary_verified_at else None,
        "verified_by": (
            parcel.boundary_verified_by.get_full_name()
            or parcel.boundary_verified_by.username
            if parcel.boundary_verified_by_id else None
        ),
        "verification_notes": None if recipient_view else parcel.boundary_verification_notes or None,
    }
    allocation_data = None
    if selected_allocation and selected_allocation.pk in allocation_ids:
        allocation_data = {
            "id": selected_allocation.pk,
            "reference": selected_allocation.reference,
            "recipient_name": selected_allocation.recipient_name,
            "allocated_at": selected_allocation.allocated_at.isoformat(),
            "status": selected_allocation.status,
            "allocating_company": company.name,
            "document": None,
        }
    return {
        "property_id": str(parcel.public_id),
        "company": {"id": company.pk, "name": company.name},
        "estate": {
            "id": parcel.estate_id,
            "name": parcel.estate.name,
            "address": parcel.estate.address,
            "state": parcel.estate.state,
            "local_government_area": parcel.estate.local_government_area,
        },
        "parcel": parcel_data,
        "allocation": allocation_data,
        "allocation_history": allocation_history,
        "allocation_document": None,
        "survey_plans": survey_plans,
        "boundary": boundary,
        "history": timeline,
    }

def _admin_membership_data(membership):
    return {
        "id": membership.pk,
        "email": membership.user.email,
        "full_name": membership.user.get_full_name() or membership.user.username,
        "role": membership.role,
        "is_active": membership.is_active,
        "created_at": membership.created_at.isoformat(),
    }

def _invitation_data(invitation):
    return {
        "id": invitation.pk,
        "email": invitation.email,
        "status": invitation.status,
        "expires_at": invitation.expires_at.isoformat(),
        "accepted_at": invitation.accepted_at.isoformat() if invitation.accepted_at else None,
        "created_at": invitation.created_at.isoformat(),
    }

def _company_master_plan(membership, layout_id):
    return EstateMasterPlan.objects.select_related("estate", "company", "uploaded_by").filter(
        pk=layout_id,
        company=membership.company,
        estate__company=membership.company,
    ).first()

def _invitation_request_rate_limited(request, action, *, limit, window_seconds):
    # Keep this in PostgreSQL rather than Django's local-memory cache. Render
    # runs multiple web workers, so local counters would permit requests to
    # bypass a throttle by reaching a different worker.
    address = request.META.get("REMOTE_ADDR", "unknown")
    digest = hashlib.sha256(f"invitation:{action}:{address}".encode("utf-8")).hexdigest()
    key = f"invite:{digest}"
    now = timezone.now()
    with transaction.atomic():
        record, _created = AuthRateLimit.objects.select_for_update().get_or_create(
            key=key,
            defaults={"attempts": 0, "expires_at": now + timedelta(seconds=window_seconds)},
        )
        if record.expires_at <= now:
            record.attempts = 0
            record.expires_at = now + timedelta(seconds=window_seconds)
            record.locked_until = None
        record.attempts += 1
        record.save(update_fields=("attempts", "expires_at", "locked_until", "updated_at"))
    return record.attempts > limit
