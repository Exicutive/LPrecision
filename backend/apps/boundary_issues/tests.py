from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase

from apps.allocations.models import Allocation
from apps.accounts.models import ResidentNotificationPreference
from apps.companies.notifications import _deliver_company_notification, _deliver_recipient_notification
from apps.companies.models import Company, CompanyMembership
from apps.estates.models import Estate
from apps.parcels.models import Parcel
from apps.platform_admin.models import PlatformAuditEvent

from .models import BoundaryIssue, BoundaryIssueEvent


User = get_user_model()


class BoundaryIssueWorkflowTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(name="Boundary Co", code="boundary-co")
        self.other_company = Company.objects.create(name="Other Boundary Co", code="other-boundary-co")
        self.admin = User.objects.create_user("admin@example.com", email="admin@example.com", password="Secure-pass-482!")
        self.other_admin = User.objects.create_user("other-admin@example.com", email="other-admin@example.com", password="Secure-pass-482!")
        self.recipient = User.objects.create_user("recipient@example.com", email="recipient@example.com", password="Secure-pass-482!")
        self.other_recipient = User.objects.create_user("other-recipient@example.com", email="other-recipient@example.com", password="Secure-pass-482!")
        CompanyMembership.objects.create(company=self.company, user=self.admin)
        CompanyMembership.objects.create(company=self.other_company, user=self.other_admin)
        self.estate = Estate.objects.create(company=self.company, name="Boundary Estate", code="boundary-estate", state="Lagos")
        self.other_estate = Estate.objects.create(company=self.other_company, name="Other Estate", code="other-estate", state="Oyo")
        self.parcel = Parcel.objects.create(
            estate=self.estate, plot_number="P-101", block="A", status=Parcel.Status.ALLOCATED,
            boundary_status=Parcel.BoundaryStatus.VERIFIED, boundary_verification_status="verified",
            boundary_geometry_version=3, boundary_coordinate_reference_system="EPSG:4326",
            boundary_geometry={"type": "Polygon", "coordinates": [[[3.4, 6.4], [3.41, 6.4], [3.41, 6.41], [3.4, 6.4]]]},
        )
        self.other_parcel = Parcel.objects.create(estate=self.other_estate, plot_number="P-201")
        self.allocation = Allocation.objects.create(
            parcel=self.parcel, reference="BOUNDARY-ALLOC-101", recipient_name="Boundary Recipient",
            recipient_email=self.recipient.email, allottee=self.recipient, status=Allocation.Status.ACTIVE,
        )
        self.other_allocation = Allocation.objects.create(
            parcel=self.other_parcel, reference="BOUNDARY-ALLOC-201", recipient_name="Boundary Recipient",
            recipient_email=self.other_recipient.email, allottee=self.other_recipient, status=Allocation.Status.ACTIVE,
        )
        self.recipient_client = Client()
        self.recipient_client.force_login(self.recipient)
        self.admin_client = Client()
        self.admin_client.force_login(self.admin)
        self.other_admin_client = Client()
        self.other_admin_client.force_login(self.other_admin)

    def submit_url(self, allocation=None):
        return f"/api/records/my-property/{(allocation or self.allocation).pk}/boundary-issues/"

    def company_url(self, issue_id=None):
        base = f"/api/records/companies/{self.company.pk}/boundary-issues/"
        return base if issue_id is None else f"{base}{issue_id}/"

    @patch("apps.boundary_issues.views.schedule_company_notification")
    def test_recipient_submission_uploads_private_photo_document_and_opt_in_gps(self, schedule_notification):
        before = self.parcel.boundary_geometry_version
        response = self.recipient_client.post(self.submit_url(), {
            "category": "missing_beacon",
            "description": "The north-west beacon appears to be missing.",
            "gps_permission": "true",
            "gps_latitude": "6.4012",
            "gps_longitude": "3.4051",
            "gps_accuracy_m": "8.5",
            "photograph": SimpleUploadedFile("beacon.jpg", b"photo-bytes", content_type="image/jpeg"),
            "supporting_document": SimpleUploadedFile("note.pdf", b"%PDF-test", content_type="application/pdf"),
        })
        self.assertEqual(response.status_code, 201, response.content)
        issue = BoundaryIssue.objects.get()
        self.addCleanup(issue.photograph.storage.delete, issue.photograph.name)
        self.addCleanup(issue.supporting_document.storage.delete, issue.supporting_document.name)
        self.assertEqual(issue.status, BoundaryIssue.Status.SUBMITTED)
        self.assertTrue(issue.gps_permission_granted)
        self.assertEqual(str(issue.gps_latitude), "6.4012000")
        self.assertTrue(issue.photograph.name.startswith("boundary-issues/photos/"))
        self.assertEqual(issue.parcel_id, self.parcel.pk)
        schedule_notification.assert_called_once()
        self.assertTrue(PlatformAuditEvent.objects.filter(action="boundary_issue.submitted", company=self.company).exists())
        self.parcel.refresh_from_db()
        self.assertEqual(self.parcel.boundary_geometry_version, before)
        self.assertEqual(BoundaryIssueEvent.objects.filter(issue=issue).count(), 1)

    def test_gps_requires_explicit_permission_and_recipient_cannot_report_other_allocation(self):
        denied = self.recipient_client.post(self.submit_url(), {
            "category": "gps_inconsistency", "description": "Position seems wrong.",
            "gps_latitude": "6.4", "gps_longitude": "3.4",
        })
        self.assertEqual(denied.status_code, 400)
        self.assertIn("Explicit permission", denied.json()["detail"])
        foreign = self.recipient_client.post(self.submit_url(self.other_allocation), {
            "category": "other", "description": "Not my plot.",
        })
        self.assertEqual(foreign.status_code, 404)
        self.assertFalse(BoundaryIssue.objects.exists())

    def test_recipient_list_only_contains_own_reports_and_company_access_is_isolated(self):
        issue = BoundaryIssue.objects.create(
            allocation=self.allocation, parcel=self.parcel, category=BoundaryIssue.Category.OTHER,
            description="Check this corner.", gps_permission_granted=True, gps_latitude="6.4", gps_longitude="3.4",
        )
        recipient_response = self.recipient_client.get(self.submit_url())
        self.assertEqual(recipient_response.status_code, 200)
        self.assertEqual([item["id"] for item in recipient_response.json()["issues"]], [issue.pk])
        company_list = self.admin_client.get(self.company_url())
        self.assertEqual(company_list.status_code, 200)
        self.assertEqual(company_list.json()["issues"][0]["reference"], issue.reference)
        self.assertNotIn("gps", company_list.json()["issues"][0])
        recipient_portal = self.recipient_client.get("/api/records/my-property/")
        self.assertEqual(recipient_portal.status_code, 200)
        self.assertEqual(recipient_portal.json()["boundary_issues"][0]["reference"], issue.reference)
        self.assertEqual(self.other_admin_client.get(self.company_url()).status_code, 403)
        self.assertEqual(self.other_admin_client.get(self.company_url(issue.pk)).status_code, 403)

    @patch("apps.boundary_issues.views.schedule_recipient_notification")
    def test_reviewer_status_and_notes_are_recorded_without_changing_geometry(self, schedule_recipient):
        issue = BoundaryIssue.objects.create(
            allocation=self.allocation, parcel=self.parcel, category=BoundaryIssue.Category.PHYSICAL_MISMATCH,
            description="Fence appears to cross the boundary.",
        )
        before = self.parcel.boundary_geometry_version
        response = self.admin_client.post(self.company_url(issue.pk) + "review/", data=(
            '{"status":"awaiting_information","notes":"Please send a photo of the west corner.",'
            '"recipient_update":"Please add a photo of the west corner when you can."}'
        ), content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        issue.refresh_from_db()
        self.assertEqual(issue.status, BoundaryIssue.Status.AWAITING_INFORMATION)
        self.assertEqual(issue.internal_review_notes, "Please send a photo of the west corner.")
        self.assertEqual(issue.recipient_update, "Please add a photo of the west corner when you can.")
        self.assertEqual(issue.events.count(), 1)
        schedule_recipient.assert_called_once()
        self.assertTrue(PlatformAuditEvent.objects.filter(action="boundary_issue.reviewed", company=self.company).exists())
        self.parcel.refresh_from_db()
        self.assertEqual(self.parcel.boundary_geometry_version, before)
        self.assertEqual(self.parcel.boundary_status, Parcel.BoundaryStatus.VERIFIED)
        recipient_response = self.recipient_client.get(self.submit_url())
        self.assertEqual(recipient_response.json()["issues"][0]["recipient_update"], issue.recipient_update)

    def test_evidence_downloads_require_report_ownership_or_company_membership(self):
        issue = BoundaryIssue.objects.create(
            allocation=self.allocation, parcel=self.parcel, category=BoundaryIssue.Category.OTHER,
            description="Please inspect.", photograph=SimpleUploadedFile("proof.png", b"image-bytes", content_type="image/png"),
        )
        self.addCleanup(issue.photograph.storage.delete, issue.photograph.name)
        recipient_url = f"{self.submit_url()}{issue.pk}/photograph/"
        company_url = f"{self.company_url(issue.pk)}photograph/"
        recipient_response = self.recipient_client.get(recipient_url)
        self.assertEqual(recipient_response.status_code, 200)
        recipient_response.close()
        admin_response = self.admin_client.get(company_url)
        self.assertEqual(admin_response.status_code, 200)
        admin_response.close()
        self.assertEqual(self.other_admin_client.get(company_url).status_code, 403)

    @patch("apps.boundary_issues.views.schedule_company_notification")
    def test_recipient_can_answer_information_request_only_for_own_report(self, schedule_notification):
        issue = BoundaryIssue.objects.create(
            allocation=self.allocation, parcel=self.parcel, category=BoundaryIssue.Category.OTHER,
            description="Please inspect this boundary marker.", status=BoundaryIssue.Status.AWAITING_INFORMATION,
            recipient_update="Please provide more details.",
        )
        endpoint = f"{self.submit_url()}{issue.pk}/respond/"
        response = self.recipient_client.post(
            endpoint, data='{"response":"I have attached a clearer description of the location."}',
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        issue.refresh_from_db()
        self.assertEqual(issue.recipient_response, "I have attached a clearer description of the location.")
        self.assertEqual(issue.status, BoundaryIssue.Status.AWAITING_INFORMATION)
        self.assertEqual(issue.events.count(), 1)
        schedule_notification.assert_called_once()
        self.assertTrue(PlatformAuditEvent.objects.filter(action="boundary_issue.additional_information_received", company=self.company).exists())
        other_response = self.recipient_client.post(
            f"/api/records/my-property/{self.other_allocation.pk}/boundary-issues/{issue.pk}/respond/",
            data='{"response":"not my report"}', content_type="application/json",
        )
        self.assertEqual(other_response.status_code, 404)

    @patch("apps.companies.notifications.send_mail", return_value=1)
    def test_existing_notification_delivery_respects_company_and_recipient_preferences(self, send_mail):
        self.company.settings = {"notification_preferences": {"boundary_issue": True}}
        self.company.save(update_fields=("settings",))
        _deliver_company_notification(
            company_id=self.company.pk, notification_type="boundary_issue",
            subject="Boundary issue", message="A report was submitted.",
        )
        send_mail.assert_called_once()
        send_mail.reset_mock()
        preference = ResidentNotificationPreference.objects.create(
            user=self.recipient, email_enabled=True, property_updates=True,
        )
        _deliver_recipient_notification(user_id=self.recipient.pk, subject="Issue update", message="Under review.")
        send_mail.assert_called_once()
        send_mail.reset_mock()
        preference.email_enabled = False
        preference.save(update_fields=("email_enabled",))
        _deliver_recipient_notification(user_id=self.recipient.pk, subject="Issue update", message="Under review.")
        send_mail.assert_not_called()

