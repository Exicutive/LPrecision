from unittest import TestCase

from apps.parcels.boundary_services import BoundaryValidationError, validate_boundary_points


class BoundaryValidationTests(TestCase):
    def test_wgs84_polygon_closes_without_duplicate_first_point(self):
        result = validate_boundary_points([
            {"point_id": "B1", "sequence": 1, "latitude": 6.45, "longitude": 3.39},
            {"point_id": "B2", "sequence": 2, "latitude": 6.45, "longitude": 3.40},
            {"point_id": "B3", "sequence": 3, "latitude": 6.46, "longitude": 3.40},
        ], "EPSG:4326", "WGS 84")
        self.assertEqual(result["geometry"]["type"], "Polygon")
        self.assertEqual(len(result["geometry"]["coordinates"][0]), 4)
        self.assertGreater(result["area_sqm"], 0)

    def test_projected_coordinates_remain_projected(self):
        result = validate_boundary_points([
            {"point_id": "1", "sequence": 1, "easting": 500000, "northing": 710000},
            {"point_id": "2", "sequence": 2, "easting": 500020, "northing": 710000},
            {"point_id": "3", "sequence": 3, "easting": 500020, "northing": 710020},
        ], "EPSG:26331", "Minna")
        self.assertEqual(result["crs"], "EPSG:26331")
        self.assertEqual(result["geometry"]["coordinates"][0][0], [500000.0, 710000.0])

    def test_self_intersecting_polygon_is_rejected(self):
        with self.assertRaisesRegex(BoundaryValidationError, "intersect"):
            validate_boundary_points([
                {"sequence": 1, "latitude": 6, "longitude": 3},
                {"sequence": 2, "latitude": 7, "longitude": 4},
                {"sequence": 3, "latitude": 7, "longitude": 3},
                {"sequence": 4, "latitude": 6, "longitude": 4},
            ], "EPSG:4326")

    def test_crs_and_consecutive_duplicate_are_required_and_checked(self):
        with self.assertRaisesRegex(BoundaryValidationError, "supported CRS"):
            validate_boundary_points([], "EPSG:9999")
        with self.assertRaisesRegex(BoundaryValidationError, "duplicates"):
            validate_boundary_points([
                {"sequence": 1, "latitude": 6, "longitude": 3},
                {"sequence": 2, "latitude": 6, "longitude": 3},
                {"sequence": 3, "latitude": 7, "longitude": 4},
            ], "EPSG:4326")
