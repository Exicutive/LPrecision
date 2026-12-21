import json
import uuid
import json
from datetime import date

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase

from apps.allocations.models import Allocation
from apps.companies.models import Company, CompanyMembership
from apps.estates.models import Estate
from apps.parcels.models import Parcel
from apps.survey_plans.models import SurveyPlan
from apps.survey_plans.models import SurveyPlanVerificationEvent
from apps.platform_admin.models import PlatformAuditEvent


User = get_user_model()


class SurveyPlanWorkflowTests(TestCase):
    def setUp(self):
        self.company = Company.objects.create(name="Survey Company", code="survey-company")
        self.other_company = Company.objects.create(name="Other Survey Co", code="other-survey")
        self.admin = User.objects.create_user(
            username="survey-admin@example.com",
            email="survey-admin@example.com",
            password="Secure-pass-482!",
        )
        self.other_admin = User.objects.create_user(
            username="other-admin@example.com",
            email="other-admin@example.com",
            password="Secure-pass-482!",
        )
        self.recipient = User.objects.create_user(
            username="survey-recipient@example.com",
            email="survey-recipient@example.com",
            password="Secure-pass-482!",
        )
        CompanyMembership.objects.create(company=self.company, user=self.admin)
        CompanyMembership.objects.create(company=self.other_company, user=self.other_admin)
        self.estate = Estate.objects.create(
            company=self.company, name="Survey Estate", code="survey-estate", state="Lagos"
        )
        self.other_estate = Estate.objects.create(
            company=self.other_company, name="Other Estate", code="other-estate", state="Oyo"
        )
        self.parcel = Parcel.objects.create(
            estate=self.estate, plot_number="P-100", block="B", status=Parcel.Status.ALLOCATED
        )
        self.other_parcel = Parcel.objects.create(
            estate=self.other_estate, plot_number="P-200", status=Parcel.Status.ALLOCATED
        )
        self.allocation = Allocation.objects.create(
            parcel=self.parcel,
            reference="SURVEY-ALLOC-100",
            recipient_name="Survey Recipient",
            recipient_email=self.recipient.email,
            allottee=self.recipient,
            status=Allocation.Status.ACTIVE,
        )
        self.other_allocation = Allocation.objects.create(
            parcel=self.other_parcel,
            reference="SURVEY-ALLOC-200",
            recipient_name="Survey Recipient",
            recipient_email=self.recipient.email,
            allottee=self.recipient,
            status=Allocation.Status.ACTIVE,
        )
        self.client = Client()
        self.client.force_login(self.admin)
        self.recipient_client = Client()
        self.recipient_client.force_login(self.recipient)

    def upload_data(self, *, allocation_id=None, document=None, **overrides):
        values = {
            "allocation_id": str(allocation_id or self.allocation.pk),
            "survey_plan_number": "SP-100",
            "surveyor_full_name": "A. Surveyor",
            "surveyor_registration_number": "REG-100",
            "survey_date": "2026-10-20",
            "stated_area": "650.2500",
            "area_unit": SurveyPlan.AreaUnit.SQUARE_METRES,
            "state": "Lagos",
            "local_government_area": "Eti-Osa",
            "location_description": "Plot 100, Survey Estate",
            "coordinate_reference_system": "EPSG:4326",
            "datum": "WGS 84",
            "notes": "Manual metadata entry",
        }
        values.update(overrides)
        values["document"] = document or SimpleUploadedFile(
            "plot-100.pdf",
            b"%PDF-1.4\nSurvey plan content",
            content_type="application/pdf",
        )
        return values

    def upload_url(self, allocation_id=None):
        return f"/api/records/my-property/{allocation_id or self.allocation.pk}/survey-plans/"

    def test_company_admin_can_compare_and_review_survey_without_changing_parcel(self):
        coordinates = [[3.40, 6.40], [3.41, 6.40], [3.41, 6.41]]
        self.parcel.boundary_status = Parcel.BoundaryStatus.VERIFIED
        self.parcel.boundary_verification_status = "verified"
        self.parcel.boundary_coordinate_reference_system = "EPSG:4326"
        self.parcel.boundary_coordinates = coordinates
        self.parcel.boundary_geometry = {"type": "Polygon", "coordinates": [coordinates + [coordinates[0]]]}
        self.parcel.boundary_geometry_version = 1
        self.parcel.save()
        plan = SurveyPlan.objects.create(
            company=self.company, estate=self.estate, parcel=self.parcel, allocation=self.allocation,
            name="SP-COMPARE", survey_plan_number="SP-COMPARE", surveyor_full_name="A. Surveyor",
            survey_date=date(2026, 10, 20), stated_area="615000", area_unit="sqm",
            coordinate_reference_system="EPSG:4326", submitted_boundary_coordinates=coordinates,
            uploaded_by=self.admin,
        )
        endpoint = f"/api/records/companies/{self.company.pk}/survey-plans/{plan.pk}/comparisons/"
        compared = self.client.post(endpoint, data=json.dumps({"accuracy_tolerance_m": 1, "area_tolerance_percent": 1}), content_type="application/json")
        self.assertEqual(compared.status_code, 201, compared.content)
        result = compared.json()["comparison"]
        self.assertEqual(result["result_status"], "requires_surveyor_review")
        self.parcel.refresh_from_db()
        self.assertEqual(self.parcel.boundary_geometry_version, 1)
        review = self.client.post(
            f"{endpoint}{result['id']}/review/", data=json.dumps({"decision": "accepted", "notes": "Measurements reviewed."}), content_type="application/json",
        )
        self.assertEqual(review.status_code, 200, review.content)
        self.assertEqual(review.json()["comparison"]["decision"], "accepted")
        transcribed = self.client.post(
            f"/api/records/companies/{self.company.pk}/survey-plans/{plan.pk}/coordinates/",
            data=json.dumps({
                "coordinate_reference_system": "EPSG:26331", "datum": "Minna",
                "points": [
                    {"point_id": "B1", "sequence": 1, "easting": 500000, "northing": 710000},
                    {"point_id": "B2", "sequence": 2, "easting": 500020, "northing": 710000},
                    {"point_id": "B3", "sequence": 3, "easting": 500020, "northing": 710020},
                ],
            }), content_type="application/json",
        )
        self.assertEqual(transcribed.status_code, 201, transcribed.content)
        self.assertEqual(transcribed.json()["survey_plan"]["coordinate_reference_system"], "EPSG:26331")
        self.assertEqual(len(transcribed.json()["survey_plan"]["survey_boundary_points"]), 3)
        self.assertEqual(transcribed.json()["coordinate_set"]["source"], "manual_transcription")
        manual = self.client.post(
            f"/api/records/companies/{self.company.pk}/survey-plans/{plan.pk}/manual-review/",
            data=json.dumps({"status": "insufficient_information", "notes": "Document checked; no independently usable coordinates."}),
            content_type="application/json",
        )
        self.assertEqual(manual.status_code, 200, manual.content)
        self.assertEqual(manual.json()["survey_plan"]["verification_status"], "insufficient_information")
        self.assertEqual(self.recipient_client.get(endpoint).status_code, 403)

    def track_uploaded_file(self, response):
        plan = SurveyPlan.objects.get(pk=response.json()["survey_plan"]["id"])
        storage = plan.document.storage
        filename = plan.document.name
        self.addCleanup(storage.delete, filename)
        return plan

    def test_property_holder_uploads_pdf_linked_to_own_allocation(self):
        response = self.recipient_client.post(self.upload_url(), self.upload_data())
        self.assertEqual(response.status_code, 201)
        plan = self.track_uploaded_file(response)
        self.assertEqual(plan.allocation_id, self.allocation.pk)
        self.assertEqual(plan.parcel_id, self.parcel.pk)
        self.assertEqual(plan.estate_id, self.estate.pk)
        self.assertEqual(plan.company_id, self.company.pk)
        self.assertEqual(plan.area_unit, SurveyPlan.AreaUnit.SQUARE_METRES)
        self.assertEqual(plan.extracted_metadata["status"], "manual_required")

    def test_upload_requires_authenticated_linked_property_holder(self):
        anonymous = Client().post(self.upload_url(), self.upload_data())
        self.assertEqual(anonymous.status_code, 302)

        forbidden = self.client.post(self.upload_url(), self.upload_data())
        self.assertEqual(forbidden.status_code, 404)

    def test_upload_rejects_unrelated_allocation_and_invalid_or_missing_pdf(self):
        invalid_pdf = self.recipient_client.post(
            self.upload_url(),
            self.upload_data(document=SimpleUploadedFile("image.pdf", b"not a PDF")),
        )
        self.assertEqual(invalid_pdf.status_code, 400)

        missing_metadata = self.recipient_client.post(
            self.upload_url(),
            self.upload_data(survey_plan_number=""),
        )
        self.assertEqual(missing_metadata.status_code, 400)

        missing_file = self.recipient_client.post(
            self.upload_url(),
            {key: value for key, value in self.upload_data().items() if key != "document"},
        )
        self.assertEqual(missing_file.status_code, 400)

    def test_duplicate_upload_for_same_allocation_is_idempotent(self):
        first = self.recipient_client.post(self.upload_url(), self.upload_data())
        self.assertEqual(first.status_code, 201)
        plan = self.track_uploaded_file(first)

        repeated = self.recipient_client.post(self.upload_url(), self.upload_data())
        self.assertEqual(repeated.status_code, 200)
        self.assertTrue(repeated.json()["duplicate"])
        self.assertEqual(repeated.json()["survey_plan"]["id"], str(plan.pk))
        self.assertEqual(SurveyPlan.objects.filter(allocation=self.allocation).count(), 1)

    def test_uploaded_coordinates_are_not_published_as_a_verified_boundary(self):
        response = self.recipient_client.post(
            self.upload_url(), self.upload_data(boundary_coordinates="[[3.4, 6.4], [3.5, 6.4], [3.5, 6.5]]")
        )
        plan = self.track_uploaded_file(response)

        self.parcel.refresh_from_db()
        self.assertEqual(self.parcel.boundary_coordinates, [])
        self.assertEqual(self.parcel.boundary_verification_status, "unverified")
        self.assertEqual(plan.submitted_boundary_coordinates, [[3.4, 6.4], [3.5, 6.4], [3.5, 6.5]])

        result = self.client.post(
            f"/api/records/companies/{self.company.pk}/survey-plans/{plan.pk}/verify/",
            data=json.dumps({"status": "verified", "notes": "Reviewed against submitted document."}),
            content_type="application/json",
        )
        self.assertEqual(result.status_code, 404)

    def test_property_holder_cannot_change_official_boundary(self):
        response = self.recipient_client.post(
            f"/api/records/my-property/{self.allocation.pk}/boundary/",
            data=json.dumps({
                "coordinate_reference_system": "EPSG:4326",
                "boundary_coordinates": [[3.4, 6.4], [3.4005, 6.4], [3.4005, 6.4005]],
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 404)
        self.parcel.refresh_from_db()
        self.assertEqual(self.parcel.boundary_coordinates, [])

    def test_company_admin_can_verify_valid_boundary_for_company_parcel(self):
        forbidden = self.recipient_client.post(
            f"/api/records/companies/{self.company.pk}/parcels/{self.parcel.pk}/boundary/",
            data=json.dumps({
                "coordinate_reference_system": "EPSG:4326",
                "boundary_coordinates": [[3.4, 6.4], [3.5, 6.4], [3.5, 6.5]],
                "confirm_verified": True,
                "verification_notes": "Resident supplied data.",
            }),
            content_type="application/json",
        )
        self.assertEqual(forbidden.status_code, 403)

        response = self.client.post(
            f"/api/records/companies/{self.company.pk}/parcels/{self.parcel.pk}/boundary/",
            data=json.dumps({"boundary_coordinates": [[3.4, 6.4], [3.5, 6.4], [3.5, 6.5]]}),
            content_type="application/json",
            HTTP_X_CSRFTOKEN="",
        )
        self.assertEqual(response.status_code, 400)

        invalid_geometry = self.client.post(
            f"/api/records/companies/{self.company.pk}/parcels/{self.parcel.pk}/boundary/",
            data=json.dumps({
                "coordinate_reference_system": "EPSG:4326",
                "boundary_coordinates": [[3.4, 6.4], [3.5, 6.5], [3.4, 6.5], [3.5, 6.4]],
                "confirm_verified": True,
                "verification_notes": "Checked against the survey record.",
            }),
            content_type="application/json",
        )
        self.assertEqual(invalid_geometry.status_code, 400)

        valid = self.client.post(
            f"/api/records/companies/{self.company.pk}/parcels/{self.parcel.pk}/boundary/",
            data=json.dumps({
                "coordinate_reference_system": "EPSG:4326",
                "boundary_coordinates": [[3.4, 6.4], [3.5, 6.4], [3.5, 6.5]],
                "confirm_verified": True,
                "verification_notes": "Checked against the survey record.",
            }),
            content_type="application/json",
        )
        self.assertEqual(valid.status_code, 200)
        self.parcel.refresh_from_db()
        self.assertEqual(self.parcel.boundary_verification_status, "verified")
        self.assertEqual(self.parcel.boundary_verified_by_id, self.admin.pk)

        resident_property = self.recipient_client.get("/api/records/my-property/")
        self.assertEqual(resident_property.status_code, 200)
        resident_allocation = next(
            item for item in resident_property.json()["allocations"]
            if item["id"] == self.allocation.pk
        )
        resident_parcel = resident_allocation["parcel"]
        self.assertTrue(resident_parcel["boundary_verified"])
        self.assertEqual(len(resident_parcel["boundary_coordinates"]), 3)

    def test_unverified_or_invalid_geometry_is_not_exposed_to_resident(self):
        self.parcel.boundary_coordinates = [[3.4, 6.4], [3.5, 6.4], [3.5, 6.5]]
        self.parcel.boundary_coordinate_reference_system = "EPSG:4326"
        self.parcel.save()

        response = self.recipient_client.get("/api/records/my-property/")
        self.assertEqual(response.status_code, 200)
        resident_parcel = response.json()["allocations"][0]["parcel"]
        self.assertFalse(resident_parcel["boundary_verified"])
        self.assertEqual(resident_parcel["boundary_coordinates"], [])
        allocations = self.recipient_client.get("/api/records/allocations/")
        self.assertEqual(allocations.status_code, 200)
        self.assertEqual(allocations.json()["allocations"][0]["parcel"]["boundary_coordinates"], [])

    def test_recipient_download_is_scoped(self):
        uploaded = self.recipient_client.post(self.upload_url(), self.upload_data())
        plan = self.track_uploaded_file(uploaded)

        correct_recipient_client = Client()
        correct_recipient_client.force_login(self.recipient)
        permitted = correct_recipient_client.get(
            f"/api/records/my-property/{self.allocation.pk}/survey-plans/{plan.pk}/download/"
        )
        self.assertEqual(permitted.status_code, 200)
        self.assertEqual(b"".join(permitted.streaming_content), b"%PDF-1.4\nSurvey plan content")

        inline_permitted = correct_recipient_client.get(
            f"/api/records/my-property/{self.allocation.pk}/survey-plans/{plan.pk}/download/?inline=1"
        )
        self.assertEqual(inline_permitted.status_code, 200)
        self.assertEqual(inline_permitted["Content-Type"], "application/pdf")
        self.assertIn("inline", inline_permitted["Content-Disposition"])
        self.assertEqual(
            inline_permitted["Content-Security-Policy"],
            "sandbox; default-src 'none'",
        )
        b"".join(inline_permitted.streaming_content)

        unrelated_allocation = correct_recipient_client.get(
            f"/api/records/my-property/{self.other_allocation.pk}/survey-plans/{plan.pk}/download/"
        )
        self.assertEqual(unrelated_allocation.status_code, 404)

        another_user = User.objects.create_user(
            username="another-recipient@example.com",
            email="another-recipient@example.com",
            password="Secure-pass-482!",
        )
        wrong_recipient_client = Client()
        wrong_recipient_client.force_login(another_user)
        denied_recipient = wrong_recipient_client.get(
            f"/api/records/my-property/{self.allocation.pk}/survey-plans/{plan.pk}/"
        )
        self.assertEqual(denied_recipient.status_code, 404)

    def test_recipient_property_passport_contains_only_their_records(self):
        uploaded = self.recipient_client.post(self.upload_url(), self.upload_data())
        plan = self.track_uploaded_file(uploaded)
        plan.verification_status = SurveyPlan.VerificationStatus.VERIFIED
        plan.verified_by = self.admin
        plan.save()
        SurveyPlanVerificationEvent.objects.create(
            survey_plan=plan,
            actor=self.admin,
            previous_status=SurveyPlan.VerificationStatus.PENDING,
            new_status=SurveyPlan.VerificationStatus.VERIFIED,
            notes="Company review completed.",
        )

        former_recipient = User.objects.create_user(
            username="former-recipient@example.com",
            email="former-recipient@example.com",
            password="Secure-pass-482!",
        )
        former_allocation = Allocation.objects.create(
            parcel=self.parcel,
            reference="SURVEY-ALLOC-OLD",
            recipient_name="Former Recipient",
            recipient_email=former_recipient.email,
            allottee=former_recipient,
            status=Allocation.Status.REVOKED,
        )
        PlatformAuditEvent.objects.create(
            actor=self.admin,
            company=self.company,
            action="allocation.revoked",
            details={
                "parcel_id": self.parcel.pk,
                "allocation_id": former_allocation.pk,
            },
        )
        PlatformAuditEvent.objects.create(
            actor=self.admin,
            company=self.company,
            action="allocation_invitation.accepted",
            details={"allocation_id": self.allocation.pk},
        )

        self.parcel.boundary_coordinates = [
            [3.4, 6.4],
            [3.5, 6.4],
            [3.5, 6.5],
        ]
        self.parcel.boundary_coordinate_reference_system = "EPSG:4326"
        self.parcel.save()

        response = self.recipient_client.get(
            f"/api/records/my-property/{self.allocation.pk}/passport/"
        )
        self.assertEqual(response.status_code, 200)
        passport = response.json()["passport"]
        self.assertEqual(passport["property_id"], str(self.parcel.public_id))
        self.assertEqual(passport["company"]["name"], self.company.name)
        self.assertEqual(passport["estate"]["name"], self.estate.name)
        self.assertEqual(passport["allocation"]["recipient_name"], "Survey Recipient")
        self.assertEqual(passport["allocation"]["status"], Allocation.Status.ACTIVE)
        self.assertIsNone(passport["allocation_document"])
        self.assertEqual(len(passport["allocation_history"]), 1)
        self.assertNotIn(
            "Former Recipient",
            json.dumps(passport),
        )
        self.assertEqual(len(passport["survey_plans"]), 1)
        self.assertEqual(
            passport["survey_plans"][0]["verification_history"][0]["new_status"],
            SurveyPlan.VerificationStatus.VERIFIED,
        )
        self.assertEqual(passport["boundary"]["registration_status"], "registered")
        self.assertEqual(passport["boundary"]["verification_status"], "unverified")
        self.assertFalse(passport["boundary"]["map_available"])
        self.assertEqual(passport["boundary"]["coordinates"], [])
        self.assertIn(
            "Allocation linked to recipient",
            [item["title"] for item in passport["history"]],
        )
        self.assertNotIn(
            "Allocation revoked",
            [item["title"] for item in passport["history"]],
        )

        wrong_recipient = Client()
        wrong_recipient.force_login(former_recipient)
        denied = wrong_recipient.get(
            f"/api/records/my-property/{self.allocation.pk}/"
        )
        self.assertEqual(denied.status_code, 404)

    def test_company_admin_passport_and_survey_download_are_company_scoped(self):
        uploaded = self.recipient_client.post(self.upload_url(), self.upload_data())
        plan = self.track_uploaded_file(uploaded)
        coordinates = [[3.4, 6.4], [3.5, 6.4], [3.5, 6.5]]
        verified_boundary = self.client.post(
            f"/api/records/companies/{self.company.pk}/parcels/{self.parcel.pk}/boundary/",
            data=json.dumps({
                "coordinate_reference_system": "EPSG:4326",
                "boundary_coordinates": coordinates,
                "confirm_verified": True,
                "verification_notes": "Checked against the survey record.",
            }),
            content_type="application/json",
        )
        self.assertEqual(verified_boundary.status_code, 200)

        passport_response = self.client.get(
            f"/api/records/companies/{self.company.pk}/parcels/{self.parcel.pk}/passport/"
        )
        self.assertEqual(passport_response.status_code, 200)
        passport = passport_response.json()["passport"]
        self.assertEqual(passport["property_id"], str(self.parcel.public_id))
        self.assertEqual(len(passport["allocation_history"]), 1)
        self.assertTrue(passport["boundary"]["map_available"])
        self.assertEqual(passport["boundary"]["map_coordinates"], coordinates)
        self.assertIn(
            "Boundary marked verified by company administrator",
            [item["title"] for item in passport["history"]],
        )
        boundary_event = next(
            item for item in passport["history"]
            if item["title"] == "Boundary marked verified by company administrator"
        )
        self.assertEqual(boundary_event["notes"], "Checked against the survey record.")
        self.assertEqual(passport["survey_plans"][0]["download_path"],
                         f"companies/{self.company.pk}/survey-plans/{plan.pk}/download")
        self.assertEqual(Parcel.objects.filter(pk=self.parcel.pk).count(), 1)

        download_url = (
            f"/api/records/companies/{self.company.pk}/survey-plans/{plan.pk}/download/"
        )
        downloaded = self.client.get(f"{download_url}?inline=1")
        self.assertEqual(downloaded.status_code, 200)
        self.assertIn("private", downloaded["Cache-Control"])
        self.assertIn("no-store", downloaded["Cache-Control"])
        self.assertEqual(downloaded["Content-Security-Policy"], "sandbox; default-src 'none'")
        downloaded_content = b"".join(downloaded.streaming_content)
        downloaded.close()
        self.assertEqual(downloaded_content, b"%PDF-1.4\nSurvey plan content")

        other_company_access = self.other_admin
        denied_passport = Client()
        denied_passport.force_login(other_company_access)
        self.assertEqual(
            denied_passport.get(
                f"/api/records/companies/{self.company.pk}/parcels/{self.parcel.pk}/passport/"
            ).status_code,
            403,
        )
        denied_download = denied_passport.get(
            f"/api/records/companies/{self.other_company.pk}/survey-plans/{plan.pk}/download/"
        )
        self.assertEqual(denied_download.status_code, 404)

        unallocated_parcel = Parcel.objects.create(
            estate=self.estate,
            plot_number="P-101",
            status=Parcel.Status.AVAILABLE,
        )
        unallocated_passport = self.client.get(
            f"/api/records/companies/{self.company.pk}/parcels/{unallocated_parcel.pk}/passport/"
        )
        self.assertEqual(unallocated_passport.status_code, 200)
        self.assertIsNone(unallocated_passport.json()["passport"]["allocation"])
        self.assertEqual(unallocated_passport.json()["passport"]["allocation_history"], [])
        self.assertEqual(unallocated_passport.json()["passport"]["survey_plans"], [])

    def test_property_passport_handles_missing_survey_and_boundary_data(self):
        response = self.recipient_client.get(
            f"/api/records/my-property/{self.allocation.pk}/"
        )
        self.assertEqual(response.status_code, 200)
        passport = response.json()["passport"]
        self.assertEqual(passport["survey_plans"], [])
        self.assertEqual(passport["boundary"]["registration_status"], "not_registered")
        self.assertEqual(passport["boundary"]["verification_status"], "unverified")
        self.assertIsNone(passport["boundary"]["coordinate_reference_system"])
        self.assertFalse(passport["boundary"]["map_available"])

    def test_model_rejects_cross_estate_parcel_relationship(self):
        plan = SurveyPlan(
            company=self.company,
            estate=self.estate,
            parcel=self.other_parcel,
            allocation=self.other_allocation,
            name="Invalid association",
            survey_plan_number="SP-CROSS",
            uploaded_by=self.admin,
        )
        with self.assertRaises(ValidationError):
            plan.full_clean(exclude=("document",))
