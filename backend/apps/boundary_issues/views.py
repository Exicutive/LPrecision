from decimal import Decimal, InvalidOperation
import mimetypes

from django.contrib.auth.decorators import login_required
from django.http import FileResponse, JsonResponse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.allocations.models import Allocation
from apps.companies.notifications import schedule_company_notification, schedule_recipient_notification
from apps.platform_admin.permissions import company_admin_required, log_event
from apps.records.api_helpers import _payload
from apps.survey_plans.models import SurveyParcelComparison, SurveyPlan

from .models import BoundaryIssue, BoundaryIssueEvent


MAX_EVIDENCE_BYTES = 10 * 1024 * 1024


def _issue_data(issue, *, include_private_location=False, include_events=False):
    data = {
        "id": issue.pk,
        "reference": issue.reference,
        "allocation_id": issue.allocation_id,
        "parcel_id": issue.parcel_id,
        "estate": {"id": issue.parcel.estate_id, "name": issue.parcel.estate.name},
        "plot_number": issue.parcel.plot_number,
        "block": issue.parcel.block,
        "category": issue.category,
        "description": issue.description,
        "status": issue.status,
        "reporting_recipient": issue.allocation.recipient_name,
        "recipient_update": issue.recipient_update or None,
        "recipient_response": issue.recipient_response or None,
        "submitted_at": issue.submitted_at.isoformat(),
        "updated_at": issue.updated_at.isoformat(),
        "photograph_available": bool(issue.photograph),
        "supporting_document_available": bool(issue.supporting_document),
        "survey_plan": (
            {"id": str(issue.survey_plan_id), "number": issue.survey_plan.survey_plan_number or issue.survey_plan.name}
            if issue.survey_plan_id else None
        ),
    }
    if include_private_location:
        data["gps"] = {
            "permission_granted": issue.gps_permission_granted,
            "latitude": str(issue.gps_latitude) if issue.gps_latitude is not None else None,
            "longitude": str(issue.gps_longitude) if issue.gps_longitude is not None else None,
            "accuracy_m": str(issue.gps_accuracy_m) if issue.gps_accuracy_m is not None else None,
        }
    if include_events:
        data.update({
            "internal_review_notes": issue.internal_review_notes or None,
            "resolution_notes": issue.resolution_notes or None,
            "events": [{
                "previous_status": event.previous_status or None,
                "new_status": event.new_status,
                "notes": event.notes or None,
                "actor": (event.actor.get_full_name() or event.actor.username) if event.actor_id else None,
                "created_at": event.created_at.isoformat(),
            } for event in issue.events.select_related("actor")],
        })
    return data


def _issue_query():
    return BoundaryIssue.objects.select_related(
        "allocation", "parcel__estate", "survey_plan"
    ).prefetch_related("events__actor")


def _upload_error(upload, *, kind):
    if not upload:
        return None
    if upload.size > MAX_EVIDENCE_BYTES:
        return f"{kind} must be 10 MB or smaller."
    content_type = (upload.content_type or "").lower()
    if kind == "Photograph" and not content_type.startswith("image/"):
        return "Photograph must be an image file."
    if kind == "Supporting document" and content_type not in {"application/pdf", "image/jpeg", "image/png", "image/webp"}:
        return "Supporting document must be a PDF or image file."
    return None


def _gps_values(post):
    permission = str(post.get("gps_permission") or "").lower() == "true"
    supplied = [post.get("gps_latitude"), post.get("gps_longitude"), post.get("gps_accuracy_m")]
    if not any(value not in (None, "") for value in supplied):
        return permission, None, None, None, None
    if not permission:
        return permission, None, None, None, "Explicit permission is required before submitting GPS information."
    if post.get("gps_latitude") in (None, "") or post.get("gps_longitude") in (None, ""):
        return permission, None, None, None, "Both latitude and longitude are required when submitting GPS information."
    try:
        latitude = Decimal(str(post.get("gps_latitude")))
        longitude = Decimal(str(post.get("gps_longitude")))
        accuracy = Decimal(str(post.get("gps_accuracy_m"))) if post.get("gps_accuracy_m") not in (None, "") else None
    except (InvalidOperation, ValueError):
        return permission, None, None, None, "GPS values must be valid numbers."
    if not latitude.is_finite() or not longitude.is_finite() or (accuracy is not None and not accuracy.is_finite()):
        return permission, None, None, None, "GPS values must be finite numbers."
    if not -90 <= latitude <= 90 or not -180 <= longitude <= 180 or (accuracy is not None and not 0 <= accuracy < 100000000):
        return permission, None, None, None, "GPS values are outside their permitted ranges."
    return permission, latitude, longitude, accuracy, None


@require_http_methods(["GET", "POST"])
@login_required
def recipient_boundary_issues(request, allocation_id):
    allocation = Allocation.objects.select_related("parcel__estate__company").filter(
        pk=allocation_id, allottee=request.user, status=Allocation.Status.ACTIVE
    ).first()
    if not allocation:
        return JsonResponse({"detail": "You can only report an issue for an active property linked to your account."}, status=404)
    if request.method == "GET":
        issues = _issue_query().filter(allocation=allocation)
        return JsonResponse({"issues": [_issue_data(issue, include_private_location=True) for issue in issues]})

    category = str(request.POST.get("category") or "")
    description = str(request.POST.get("description") or "").strip()
    if category not in BoundaryIssue.Category.values:
        return JsonResponse({"detail": "Choose a supported issue category."}, status=400)
    if not description or len(description) > 5000:
        return JsonResponse({"detail": "Provide an issue description of up to 5,000 characters."}, status=400)
    photograph, document = request.FILES.get("photograph"), request.FILES.get("supporting_document")
    for upload, kind in ((photograph, "Photograph"), (document, "Supporting document")):
        if error := _upload_error(upload, kind=kind):
            return JsonResponse({"detail": error}, status=400)
    permission, latitude, longitude, accuracy, gps_error = _gps_values(request.POST)
    if gps_error:
        return JsonResponse({"detail": gps_error}, status=400)
    issue = BoundaryIssue.objects.create(
        allocation=allocation, parcel=allocation.parcel, category=category, description=description,
        survey_plan=SurveyPlan.objects.filter(allocation=allocation).order_by("-uploaded_at").first(),
        photograph=photograph, supporting_document=document, gps_permission_granted=permission,
        gps_latitude=latitude, gps_longitude=longitude, gps_accuracy_m=accuracy,
    )
    BoundaryIssueEvent.objects.create(issue=issue, actor=request.user, new_status=BoundaryIssue.Status.SUBMITTED, notes="Report submitted by recipient.")
    company = allocation.parcel.estate.company
    log_event(actor=request.user, action="boundary_issue.submitted", company=company, details={
        "issue_id": issue.pk, "reference": issue.reference, "parcel_id": allocation.parcel_id, "allocation_id": allocation.pk,
    })
    schedule_company_notification(
        company_id=company.pk, notification_type="boundary_issue",
        subject=f"New boundary issue report: {issue.reference}",
        message=f"A boundary issue was reported for plot {allocation.parcel.plot_number} in {allocation.parcel.estate.name}. Reference: {issue.reference}.",
    )
    return JsonResponse({"issue": _issue_data(_issue_query().get(pk=issue.pk), include_private_location=True)}, status=201)


def _company_issue(request, company_id, issue_id):
    membership = company_admin_required(request, company_id)
    if not membership:
        return None, None, JsonResponse({"detail": "Company administrator access is required for this company."}, status=403)
    issue = _issue_query().filter(pk=issue_id, parcel__estate__company=membership.company).first()
    if not issue:
        return None, None, JsonResponse({"detail": "Boundary issue not found."}, status=404)
    return membership, issue, None


@require_GET
@login_required
def company_boundary_issues(request, company_id):
    membership = company_admin_required(request, company_id)
    if not membership:
        return JsonResponse({"detail": "Company administrator access is required for this company."}, status=403)
    issues = _issue_query().filter(parcel__estate__company=membership.company)
    estate_id, plot, category, status = request.GET.get("estate"), request.GET.get("plot"), request.GET.get("category"), request.GET.get("status")
    if estate_id:
        issues = issues.filter(parcel__estate_id=estate_id)
    if plot:
        issues = issues.filter(parcel__plot_number__icontains=plot.strip())
    if category in BoundaryIssue.Category.values:
        issues = issues.filter(category=category)
    if status in BoundaryIssue.Status.values:
        issues = issues.filter(status=status)
    return JsonResponse({"issues": [_issue_data(issue) for issue in issues], "categories": list(BoundaryIssue.Category.values), "statuses": list(BoundaryIssue.Status.values)})


@require_GET
@login_required
def company_boundary_issue_detail(request, company_id, issue_id):
    _membership, issue, error = _company_issue(request, company_id, issue_id)
    if error:
        return error
    comparisons = SurveyParcelComparison.objects.filter(parcel=issue.parcel).order_by("-compared_at")[:10]
    return JsonResponse({
        "issue": _issue_data(issue, include_private_location=True, include_events=True),
        "boundary": {
            "status": issue.parcel.boundary_status, "geometry": issue.parcel.boundary_geometry,
            "coordinate_reference_system": issue.parcel.boundary_coordinate_reference_system,
            "geometry_version": issue.parcel.boundary_geometry_version,
        },
        "boundary_history": [{
            "version": version.version, "status": version.status,
            "submitted_at": version.submitted_at.isoformat(),
            "reviewed_at": version.reviewed_at.isoformat() if version.reviewed_at else None,
            "review_notes": version.review_notes,
        } for version in issue.parcel.boundary_versions.order_by("-version")[:10]],
        "survey_plans": [{
            "id": str(plan.pk), "number": plan.survey_plan_number or plan.name,
            "status": plan.verification_status,
            "download_path": f"companies/{company_id}/survey-plans/{plan.pk}/download" if plan.document else None,
        } for plan in SurveyPlan.objects.filter(parcel=issue.parcel, company_id=company_id)],
        "comparisons": [{"id": item.pk, "status": item.result_status, "compared_at": item.compared_at.isoformat(), "results": item.results} for item in comparisons],
    })


@require_POST
@login_required
def company_boundary_issue_review(request, company_id, issue_id):
    membership, issue, error = _company_issue(request, company_id, issue_id)
    if error:
        return error
    payload = _payload(request)
    if payload is None:
        return JsonResponse({"detail": "Send a valid JSON request."}, status=400)
    next_status = str(payload.get("status") or "")
    notes = str(payload.get("notes") or "").strip()
    if next_status not in BoundaryIssue.Status.values or next_status == BoundaryIssue.Status.SUBMITTED:
        return JsonResponse({"detail": "Choose a valid review status."}, status=400)
    if not notes or len(notes) > 5000:
        return JsonResponse({"detail": "Provide review notes of up to 5,000 characters."}, status=400)
    previous_status = issue.status
    issue.status = next_status
    issue.internal_review_notes = notes
    issue.recipient_update = str(payload.get("recipient_update") or "").strip()[:5000]
    if next_status in {BoundaryIssue.Status.RESOLVED, BoundaryIssue.Status.REJECTED}:
        issue.resolution_notes = notes
    issue.save(update_fields=("status", "internal_review_notes", "recipient_update", "resolution_notes", "updated_at"))
    BoundaryIssueEvent.objects.create(issue=issue, actor=request.user, previous_status=previous_status, new_status=next_status, notes=notes)
    log_event(actor=request.user, action="boundary_issue.reviewed", company=membership.company, details={"issue_id": issue.pk, "reference": issue.reference, "parcel_id": issue.parcel_id, "previous_status": previous_status, "status": next_status})
    if issue.allocation.allottee_id:
        schedule_recipient_notification(
            user_id=issue.allocation.allottee_id,
            subject=f"Boundary issue update: {issue.reference}",
            message=f"Your boundary issue report for plot {issue.parcel.plot_number} is now {issue.get_status_display()}. Sign in to TerraLedger for the latest information.",
        )
    return JsonResponse({"issue": _issue_data(_issue_query().get(pk=issue.pk), include_private_location=True, include_events=True)})


def _issue_for_recipient(request, allocation_id, issue_id):
    return _issue_query().filter(pk=issue_id, allocation_id=allocation_id, allocation__allottee=request.user, allocation__status=Allocation.Status.ACTIVE).first()


@require_POST
@login_required
def recipient_boundary_issue_respond(request, allocation_id, issue_id):
    issue = _issue_for_recipient(request, allocation_id, issue_id)
    if not issue:
        return JsonResponse({"detail": "Boundary issue not found for this active allocation."}, status=404)
    if issue.status != BoundaryIssue.Status.AWAITING_INFORMATION:
        return JsonResponse({"detail": "Additional information can only be sent when requested by the reviewer."}, status=400)
    payload = _payload(request)
    if payload is None:
        return JsonResponse({"detail": "Send a valid JSON request."}, status=400)
    response_text = str(payload.get("response") or "").strip()
    if not response_text or len(response_text) > 5000:
        return JsonResponse({"detail": "Provide additional information of up to 5,000 characters."}, status=400)
    issue.recipient_response = response_text
    issue.save(update_fields=("recipient_response", "updated_at"))
    BoundaryIssueEvent.objects.create(
        issue=issue, actor=request.user, previous_status=issue.status, new_status=issue.status,
        notes="Recipient provided additional information.",
    )
    company = issue.parcel.estate.company
    log_event(actor=request.user, action="boundary_issue.additional_information_received", company=company, details={
        "issue_id": issue.pk, "reference": issue.reference, "parcel_id": issue.parcel_id,
    })
    schedule_company_notification(
        company_id=company.pk, notification_type="boundary_issue",
        subject=f"Additional information received: {issue.reference}",
        message=f"Additional information was provided for boundary issue {issue.reference}, plot {issue.parcel.plot_number}.",
    )
    return JsonResponse({"issue": _issue_data(issue, include_private_location=True)})


def _file_response(upload, filename, *, inline=False):
    content_type = mimetypes.guess_type(filename or "")[0] if inline else "application/octet-stream"
    response = FileResponse(
        upload.open("rb"), as_attachment=not inline, filename=filename or "boundary-issue-evidence",
        content_type=content_type or "application/octet-stream",
    )
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    if inline:
        response["Content-Security-Policy"] = "sandbox; default-src 'none'; style-src 'unsafe-inline'"
    return response


@require_GET
@login_required
def recipient_boundary_issue_evidence(request, allocation_id, issue_id, evidence_type):
    issue = _issue_for_recipient(request, allocation_id, issue_id)
    upload = issue.photograph if issue and evidence_type == "photograph" else issue.supporting_document if issue and evidence_type == "document" else None
    if not upload:
        return JsonResponse({"detail": "Boundary issue evidence not found."}, status=404)
    return _file_response(upload, upload.name.rsplit("/", 1)[-1], inline=evidence_type == "photograph")


@require_GET
@login_required
def company_boundary_issue_evidence(request, company_id, issue_id, evidence_type):
    _membership, issue, error = _company_issue(request, company_id, issue_id)
    if error:
        return error
    upload = issue.photograph if evidence_type == "photograph" else issue.supporting_document if evidence_type == "document" else None
    if not upload:
        return JsonResponse({"detail": "Boundary issue evidence not found."}, status=404)
    return _file_response(upload, upload.name.rsplit("/", 1)[-1], inline=evidence_type == "photograph")
