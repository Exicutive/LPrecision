"""Conservative, reusable survey-plan to approved-parcel comparison support.

The deployment does not require PostGIS.  This service only compares coordinates
when both sides declare the same supported CRS; it never guesses a transformation.
An installation with a surveyed CRS transformation service can replace
``normalise_to_common_crs`` without changing callers or stored result shape.
"""

import math
from decimal import Decimal

from apps.parcels.boundary_services import (
    BoundaryValidationError, SUPPORTED_CRS, normalise_crs, validate_boundary_points,
)
from apps.parcels.models import Parcel
from apps.survey_plans.models import SurveyParcelComparison


class SurveyComparisonError(ValueError):
    pass


def _point_distance_m(first, second, crs):
    if SUPPORTED_CRS[crs] == "projected":
        return math.hypot(first[0] - second[0], first[1] - second[1])
    latitude = math.radians((first[1] + second[1]) / 2)
    return math.hypot((first[0] - second[0]) * 111_320 * math.cos(latitude), (first[1] - second[1]) * 110_574)


def _point_segment_distance(point, start, end, crs):
    dx, dy = end[0] - start[0], end[1] - start[1]
    length_squared = dx * dx + dy * dy
    if not length_squared:
        return _point_distance_m(point, start, crs)
    position = max(0, min(1, ((point[0] - start[0]) * dx + (point[1] - start[1]) * dy) / length_squared))
    nearest = (start[0] + position * dx, start[1] + position * dy)
    return _point_distance_m(point, nearest, crs)


def _hausdorff_m(first, second, crs):
    def directed(source, target):
        return max(min(_point_segment_distance(point, target[index], target[(index + 1) % len(target)], crs) for index in range(len(target))) for point in source)
    return max(directed(first, second), directed(second, first))


def _orientation(first, second, third):
    return (second[0] - first[0]) * (third[1] - first[1]) - (second[1] - first[1]) * (third[0] - first[0])


def _segments_intersect(first_start, first_end, second_start, second_end):
    a, b = _orientation(first_start, first_end, second_start), _orientation(first_start, first_end, second_end)
    c, d = _orientation(second_start, second_end, first_start), _orientation(second_start, second_end, first_end)
    return (a == 0 or b == 0 or (a > 0) != (b > 0)) and (c == 0 or d == 0 or (c > 0) != (d > 0))


def _point_in_polygon(point, polygon):
    inside = False
    for index, start in enumerate(polygon):
        end = polygon[(index + 1) % len(polygon)]
        if (start[1] > point[1]) != (end[1] > point[1]):
            crossing = (end[0] - start[0]) * (point[1] - start[1]) / (end[1] - start[1]) + start[0]
            if point[0] < crossing:
                inside = not inside
    return inside


def _intersects(first, second):
    if any(_point_in_polygon(point, second) for point in first) or any(_point_in_polygon(point, first) for point in second):
        return True
    return any(
        _segments_intersect(start, first[(index + 1) % len(first)], other_start, second[(other_index + 1) % len(second)])
        for index, start in enumerate(first) for other_index, other_start in enumerate(second)
    )


def _bearing_degrees(start, end):
    return (math.degrees(math.atan2(end[0] - start[0], end[1] - start[1])) + 360) % 360


def _bearing_difference(first, second):
    return abs((first - second + 180) % 360 - 180)


def _canonical_points(raw, crs):
    if not isinstance(raw, list):
        raise SurveyComparisonError("Boundary coordinates are missing or malformed.")
    if raw and isinstance(raw[0], dict):
        points = raw
    else:
        geographic = SUPPORTED_CRS[crs] == "geographic"
        points = []
        for index, coordinate in enumerate(raw, start=1):
            if not isinstance(coordinate, (list, tuple)) or len(coordinate) != 2:
                raise SurveyComparisonError("Boundary coordinates must contain coordinate pairs.")
            point = {"point_id": str(index), "sequence": index}
            point.update({"longitude": coordinate[0], "latitude": coordinate[1]} if geographic else {"easting": coordinate[0], "northing": coordinate[1]})
            points.append(point)
    try:
        result = validate_boundary_points(points, crs)
    except BoundaryValidationError as error:
        raise SurveyComparisonError(str(error)) from error
    coordinates = [(point["longitude"], point["latitude"]) if crs == "EPSG:4326" else (point["easting"], point["northing"]) for point in result["points"]]
    return result, coordinates


def _parcel_source(parcel):
    if parcel.boundary_geometry and parcel.boundary_geometry.get("type") == "Polygon":
        return parcel.boundary_geometry.get("coordinates", [[]])[0][:-1]
    return parcel.boundary_coordinates


def _survey_source(plan, coordinate_set=None):
    if coordinate_set is not None:
        return coordinate_set.points
    return getattr(plan, "survey_boundary_points", None) or plan.submitted_boundary_coordinates


def _result(status, warnings, measurements=None, **extra):
    return {"status": status, "warnings": warnings, "measurements": measurements or {}, **extra}


def compare_survey_plan(plan, *, coordinate_set=None, accuracy_tolerance_m=None, area_tolerance_percent=None):
    """Return structured comparison output without mutating parcel or allocation data."""
    parcel = plan.parcel
    if not parcel:
        return _result(SurveyParcelComparison.ResultStatus.MISSING_INFORMATION, ["The survey plan is not associated with a parcel."])
    if parcel.boundary_status != Parcel.BoundaryStatus.VERIFIED and parcel.boundary_verification_status != "verified":
        return _result(SurveyParcelComparison.ResultStatus.MISSING_INFORMATION, ["The associated parcel does not have an approved boundary for comparison."])
    if not _survey_source(plan, coordinate_set):
        return _result(SurveyParcelComparison.ResultStatus.MISSING_INFORMATION, ["The survey plan has no submitted boundary coordinates. Uploaded documents are not automatically extracted."])
    survey_crs_value = coordinate_set.coordinate_reference_system if coordinate_set else plan.coordinate_reference_system
    if not survey_crs_value or not parcel.boundary_coordinate_reference_system:
        return _result(SurveyParcelComparison.ResultStatus.MISSING_INFORMATION, ["Both the survey plan and parcel require a declared CRS before comparison."])
    try:
        survey_crs = normalise_crs(survey_crs_value)
        parcel_crs = normalise_crs(parcel.boundary_coordinate_reference_system)
    except BoundaryValidationError as error:
        return _result(SurveyParcelComparison.ResultStatus.CRS_MISMATCH, [str(error)])
    if survey_crs != parcel_crs:
        return _result(SurveyParcelComparison.ResultStatus.CRS_MISMATCH, [
            f"Survey plan CRS ({survey_crs}) and parcel CRS ({parcel_crs}) differ. No reliable transformation service is configured.",
        ], survey_crs=survey_crs, parcel_crs=parcel_crs)
    try:
        survey, survey_points = _canonical_points(_survey_source(plan, coordinate_set), survey_crs)
        registered, parcel_points = _canonical_points(_parcel_source(parcel), parcel_crs)
    except SurveyComparisonError as error:
        return _result(SurveyParcelComparison.ResultStatus.INVALID_GEOMETRY, [str(error)], survey_crs=survey_crs, parcel_crs=parcel_crs)

    hausdorff = _hausdorff_m(survey_points, parcel_points, survey_crs)
    intersects = _intersects(survey_points, parcel_points)
    survey_area, parcel_area = float(survey["area_sqm"]), float(registered["area_sqm"])
    area_difference = abs(survey_area - parcel_area)
    area_percent = (area_difference / parcel_area * 100) if parcel_area else None
    distances = [_point_distance_m(survey_points[index], survey_points[(index + 1) % len(survey_points)], survey_crs) for index in range(len(survey_points))]
    registered_distances = [_point_distance_m(parcel_points[index], parcel_points[(index + 1) % len(parcel_points)], survey_crs) for index in range(len(parcel_points))]
    bearings = [_bearing_degrees(survey_points[index], survey_points[(index + 1) % len(survey_points)]) for index in range(len(survey_points))]
    registered_bearings = [_bearing_degrees(parcel_points[index], parcel_points[(index + 1) % len(parcel_points)]) for index in range(len(parcel_points))]
    warnings = list(survey["warnings"]) + list(registered["warnings"])
    measurements = {
        "survey_area_sqm": round(survey_area, 4), "parcel_area_sqm": round(parcel_area, 4),
        "area_difference_sqm": round(area_difference, 4), "area_difference_percent": round(area_percent, 4) if area_percent is not None else None,
        "hausdorff_distance_m": round(hausdorff, 4), "intersects": intersects,
        "survey_point_count": len(survey_points), "parcel_point_count": len(parcel_points),
        "survey_side_distances_m": [round(value, 4) for value in distances],
        "parcel_side_distances_m": [round(value, 4) for value in registered_distances],
        "survey_bearings_degrees": [round(value, 4) for value in bearings],
        "parcel_bearings_degrees": [round(value, 4) for value in registered_bearings],
        "survey_beacon_identifiers": [point["point_id"] for point in survey["points"]],
        "parcel_beacon_identifiers": [point["point_id"] for point in registered["points"]],
    }
    survey_identifiers = [point["point_id"] for point in survey["points"]]
    parcel_identifiers = [point["point_id"] for point in registered["points"]]
    measurements["survey_beacon_identifiers"] = survey_identifiers
    measurements["parcel_beacon_identifiers"] = parcel_identifiers
    beacon_mismatch = set(survey_identifiers) != set(parcel_identifiers) and not (set(survey_identifiers) <= {str(index) for index in range(1, len(survey_identifiers) + 1)})
    if beacon_mismatch:
        warnings.append("Survey beacon identifiers differ from the registered parcel identifiers.")
    if len(survey_points) != len(parcel_points):
        warnings.append("The survey and parcel have different point counts; side-distance and bearing comparison needs surveyor review.")
    elif len(survey_points) > 1:
        measurements["maximum_side_distance_difference_m"] = round(max(abs(first - second) for first, second in zip(distances, registered_distances)), 4)
        measurements["maximum_bearing_difference_degrees"] = round(max(_bearing_difference(first, second) for first, second in zip(bearings, registered_bearings)), 4)
    if plan.stated_area is not None:
        stated_sqm = float(plan.stated_area) * {"sqm": 1, "ha": 10_000, "acres": 4046.8564224, "sqft": 0.09290304}.get(plan.area_unit, 1)
        measurements["stated_area_sqm"] = round(stated_sqm, 4)
        measurements["stated_vs_survey_area_difference_sqm"] = round(abs(stated_sqm - survey_area), 4)
    provenance = {
        "coordinate_set_id": getattr(coordinate_set, "pk", None),
        "source": getattr(coordinate_set, "source", "legacy_submission"),
        "source_document_version": getattr(coordinate_set, "source_document_version", plan.checksum or None),
        "independence": getattr(coordinate_set, "independence", "unknown"),
        "parcel_boundary_method": getattr(parcel, "boundary_registration_method", "") or None,
    }
    if provenance["independence"] == "same_as_parcel":
        warnings.append("The survey coordinates are identified as the same source as the parcel boundary; this cannot establish an independent match.")
        status = SurveyParcelComparison.ResultStatus.INSUFFICIENT_EVIDENCE
    elif provenance["independence"] == "unknown":
        warnings.append("The independence of this coordinate source has not been established; a consistent result is not an independent verification.")
        status = SurveyParcelComparison.ResultStatus.REQUIRES_SURVEYOR_REVIEW
    elif accuracy_tolerance_m is None or area_tolerance_percent is None:
        warnings.append("Survey accuracy and area tolerances were not supplied; the result requires surveyor review.")
        status = SurveyParcelComparison.ResultStatus.REQUIRES_SURVEYOR_REVIEW
    elif not intersects:
        warnings.append("The survey and registered parcel polygons do not intersect.")
        status = SurveyParcelComparison.ResultStatus.BOUNDARY_DISCREPANCY
    elif hausdorff > accuracy_tolerance_m:
        warnings.append("Boundary point separation exceeds the supplied survey-accuracy tolerance.")
        status = SurveyParcelComparison.ResultStatus.BOUNDARY_DISCREPANCY
    elif area_percent is not None and area_percent > area_tolerance_percent:
        warnings.append("Area difference exceeds the supplied area tolerance.")
        status = SurveyParcelComparison.ResultStatus.AREA_DISCREPANCY
    elif beacon_mismatch:
        status = SurveyParcelComparison.ResultStatus.BEACON_MISMATCH
    elif not all(_point_in_polygon(point, parcel_points) for point in survey_points) and not all(_point_in_polygon(point, survey_points) for point in parcel_points) and hausdorff > 0.001:
        warnings.append("The polygons partly intersect but neither contains the other; review for a possible overlap.")
        status = SurveyParcelComparison.ResultStatus.POSSIBLE_OVERLAP
    else:
        status = SurveyParcelComparison.ResultStatus.CONSISTENT
    return _result(status, warnings, measurements, survey_crs=survey_crs, parcel_crs=parcel_crs,
                   survey_geometry=survey["geometry"], parcel_geometry=registered["geometry"],
                   survey_points=survey["points"], parcel_points=registered["points"], coordinate_provenance=provenance)
