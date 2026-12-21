from types import SimpleNamespace
from unittest import TestCase

from apps.parcels.models import Parcel
from apps.survey_plans.comparison import compare_survey_plan
from apps.survey_plans.models import SurveyParcelComparison


def plan_with(survey_points, *, survey_crs="EPSG:4326", parcel_points=None, parcel_crs="EPSG:4326"):
    parcel_points = parcel_points if parcel_points is not None else survey_points
    parcel = SimpleNamespace(
        boundary_status=Parcel.BoundaryStatus.VERIFIED,
        boundary_verification_status="verified",
        boundary_coordinate_reference_system=parcel_crs,
        boundary_geometry={}, boundary_coordinates=parcel_points,
    )
    return SimpleNamespace(
        parcel=parcel, submitted_boundary_coordinates=survey_points,
        survey_boundary_points=[], coordinate_reference_system=survey_crs, stated_area=None, area_unit="sqm", checksum="survey-v1",
    )


def independent_set(points, crs="EPSG:4326"):
    values = []
    for index, point in enumerate(points, start=1):
        value = {"point_id": str(index), "sequence": index}
        if crs == "EPSG:4326":
            value.update({"longitude": point[0], "latitude": point[1]})
        else:
            value.update({"easting": point[0], "northing": point[1]})
        values.append(value)
    return SimpleNamespace(pk=99, points=values, coordinate_reference_system=crs, source="independently_supplied", source_document_version="external-v1", independence="independent")


class SurveyParcelComparisonServiceTests(TestCase):
    coordinates = [[3.40, 6.40], [3.41, 6.40], [3.41, 6.41]]

    def test_matching_coordinates_are_consistent_with_declared_tolerances(self):
        result = compare_survey_plan(
            plan_with(self.coordinates), coordinate_set=independent_set(self.coordinates), accuracy_tolerance_m=1, area_tolerance_percent=1,
        )
        self.assertEqual(result["status"], SurveyParcelComparison.ResultStatus.CONSISTENT)
        self.assertEqual(result["measurements"]["hausdorff_distance_m"], 0)

    def test_shifted_polygon_is_boundary_discrepancy(self):
        shifted = [[3.42, 6.40], [3.43, 6.40], [3.43, 6.41]]
        result = compare_survey_plan(
            plan_with(shifted, parcel_points=self.coordinates), coordinate_set=independent_set(shifted), accuracy_tolerance_m=3, area_tolerance_percent=1,
        )
        self.assertEqual(result["status"], SurveyParcelComparison.ResultStatus.BOUNDARY_DISCREPANCY)

    def test_partial_overlap_is_flagged(self):
        overlap = [[3.405, 6.40], [3.415, 6.40], [3.415, 6.41]]
        result = compare_survey_plan(
            plan_with(overlap, parcel_points=self.coordinates), coordinate_set=independent_set(overlap), accuracy_tolerance_m=10_000, area_tolerance_percent=100,
        )
        self.assertEqual(result["status"], SurveyParcelComparison.ResultStatus.POSSIBLE_OVERLAP)

    def test_crs_mismatch_and_missing_coordinates_are_not_assumed(self):
        mismatch = compare_survey_plan(
            plan_with(self.coordinates, survey_crs="EPSG:26331"), accuracy_tolerance_m=1, area_tolerance_percent=1,
        )
        self.assertEqual(mismatch["status"], SurveyParcelComparison.ResultStatus.CRS_MISMATCH)
        missing = compare_survey_plan(
            plan_with([], parcel_points=self.coordinates), accuracy_tolerance_m=1, area_tolerance_percent=1,
        )
        self.assertEqual(missing["status"], SurveyParcelComparison.ResultStatus.MISSING_INFORMATION)

    def test_no_tolerances_requires_surveyor_review(self):
        result = compare_survey_plan(plan_with(self.coordinates))
        self.assertEqual(result["status"], SurveyParcelComparison.ResultStatus.REQUIRES_SURVEYOR_REVIEW)

    def test_unknown_coordinate_provenance_requires_surveyor_review(self):
        result = compare_survey_plan(plan_with(self.coordinates), accuracy_tolerance_m=1, area_tolerance_percent=1)
        self.assertEqual(result["status"], SurveyParcelComparison.ResultStatus.REQUIRES_SURVEYOR_REVIEW)

    def test_same_coordinate_source_is_not_independent_evidence(self):
        coordinate_set = SimpleNamespace(
            pk=12, points=[
                {"point_id": "B1", "sequence": 1, "latitude": 6.40, "longitude": 3.40},
                {"point_id": "B2", "sequence": 2, "latitude": 6.40, "longitude": 3.41},
                {"point_id": "B3", "sequence": 3, "latitude": 6.41, "longitude": 3.41},
            ], coordinate_reference_system="EPSG:4326", source="manual_transcription",
            source_document_version="document-v1", independence="same_as_parcel",
        )
        result = compare_survey_plan(
            plan_with(self.coordinates), coordinate_set=coordinate_set, accuracy_tolerance_m=1, area_tolerance_percent=1,
        )
        self.assertEqual(result["status"], SurveyParcelComparison.ResultStatus.INSUFFICIENT_EVIDENCE)
        self.assertEqual(result["coordinate_provenance"]["independence"], "same_as_parcel")

    def test_beacon_mismatch_is_reported_when_geometry_otherwise_matches(self):
        coordinate_set = SimpleNamespace(
            pk=13, points=[
                {"point_id": "A1", "sequence": 1, "latitude": 6.40, "longitude": 3.40},
                {"point_id": "A2", "sequence": 2, "latitude": 6.40, "longitude": 3.41},
                {"point_id": "A3", "sequence": 3, "latitude": 6.41, "longitude": 3.41},
            ], coordinate_reference_system="EPSG:4326", source="independently_supplied",
            source_document_version="external-v1", independence="independent",
        )
        result = compare_survey_plan(
            plan_with(self.coordinates), coordinate_set=coordinate_set, accuracy_tolerance_m=1, area_tolerance_percent=1,
        )
        self.assertEqual(result["status"], SurveyParcelComparison.ResultStatus.BEACON_MISMATCH)
