"""Validation and serialisation for manually registered parcel boundaries.

No coordinate conversion is attempted here.  A submitted CRS is retained exactly as
declared; transforming a survey coordinate system requires survey-grade tooling and
must not be guessed by the application.
"""

import math
from decimal import Decimal


class BoundaryValidationError(ValueError):
    pass


SUPPORTED_CRS = {
    "EPSG:4326": "geographic",
    # Common WGS84 UTM / Nigerian Minna systems.  These projected systems use metres.
    "EPSG:26331": "projected",
    "EPSG:26332": "projected",
    "EPSG:32631": "projected",
    "EPSG:32632": "projected",
    "EPSG:32633": "projected",
}


def normalise_crs(value):
    crs = str(value or "").strip().upper().replace(" ", "")
    aliases = {"WGS84": "EPSG:4326", "WGS-84": "EPSG:4326"}
    crs = aliases.get(crs, crs)
    if crs not in SUPPORTED_CRS:
        raise BoundaryValidationError(
            "Choose a supported CRS: EPSG:4326, EPSG:26331, EPSG:26332, EPSG:32631, EPSG:32632, or EPSG:32633."
        )
    return crs


def _number(value, field, point_label):
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise BoundaryValidationError(f"{point_label}: {field} must be a number.") from error
    if not math.isfinite(number):
        raise BoundaryValidationError(f"{point_label}: {field} must be finite.")
    return number


def _orientation(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on_segment(a, b, c):
    return min(a[0], c[0]) <= b[0] <= max(a[0], c[0]) and min(a[1], c[1]) <= b[1] <= max(a[1], c[1])


def _segments_intersect(a, b, c, d):
    one, two, three, four = _orientation(a, b, c), _orientation(a, b, d), _orientation(c, d, a), _orientation(c, d, b)
    if one == 0 and _on_segment(a, c, b): return True
    if two == 0 and _on_segment(a, d, b): return True
    if three == 0 and _on_segment(c, a, d): return True
    if four == 0 and _on_segment(c, b, d): return True
    return (one > 0) != (two > 0) and (three > 0) != (four > 0)


def _area(points, crs):
    # Equirectangular local projection for WGS84; projected CRS coordinates are metres.
    values = points
    if SUPPORTED_CRS[crs] == "geographic":
        latitude = sum(point[1] for point in points) / len(points)
        x_factor = 111_320 * math.cos(math.radians(latitude))
        values = [(x * x_factor, y * 110_574) for x, y in points]
    return abs(sum(
        values[i][0] * values[(i + 1) % len(values)][1] - values[(i + 1) % len(values)][0] * values[i][1]
        for i in range(len(values))
    )) / 2


def validate_boundary_points(points, coordinate_reference_system, datum=""):
    """Return canonical points, GeoJSON polygon, area and non-blocking warnings."""
    crs = normalise_crs(coordinate_reference_system)
    if not isinstance(points, list) or not 3 <= len(points) <= 1000:
        raise BoundaryValidationError("Provide between three and 1,000 boundary points.")
    source_kind = "latlon" if SUPPORTED_CRS[crs] == "geographic" else "easting_northing"
    canonical, coordinates = [], []
    for position, raw in enumerate(points, start=1):
        if not isinstance(raw, dict):
            raise BoundaryValidationError(f"Point {position} must be an object with coordinate fields.")
        label = str(raw.get("point_id") or raw.get("beacon_number") or position).strip()
        sequence = raw.get("sequence", position)
        try:
            sequence = int(sequence)
        except (TypeError, ValueError) as error:
            raise BoundaryValidationError(f"Point {label}: sequence must be a whole number.") from error
        if sequence != position:
            raise BoundaryValidationError("Boundary points must have consecutive sequence values starting at 1.")
        if source_kind == "latlon":
            latitude = _number(raw.get("latitude"), "latitude", f"Point {label}")
            longitude = _number(raw.get("longitude"), "longitude", f"Point {label}")
            if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
                raise BoundaryValidationError(f"Point {label}: latitude or longitude is outside its valid range.")
            coordinate = (longitude, latitude)
            point = {"point_id": label, "sequence": sequence, "latitude": latitude, "longitude": longitude}
        else:
            easting = _number(raw.get("easting"), "easting", f"Point {label}")
            northing = _number(raw.get("northing"), "northing", f"Point {label}")
            coordinate = (easting, northing)
            point = {"point_id": label, "sequence": sequence, "easting": easting, "northing": northing}
        notes = str(raw.get("notes") or "").strip()
        if len(label) > 100 or len(notes) > 2000:
            raise BoundaryValidationError("Point identifiers must be at most 100 characters and notes at most 2,000.")
        if notes: point["notes"] = notes
        if coordinates and coordinate == coordinates[-1]:
            raise BoundaryValidationError("Consecutive boundary points cannot be duplicates.")
        canonical.append(point)
        coordinates.append(coordinate)
    if coordinates[0] == coordinates[-1]:
        raise BoundaryValidationError("Do not repeat the first point; the polygon is closed automatically.")
    if len(set(coordinates)) < 3:
        raise BoundaryValidationError("A polygon needs at least three distinct points.")
    for i, start in enumerate(coordinates):
        end = coordinates[(i + 1) % len(coordinates)]
        for j in range(i + 1, len(coordinates)):
            if abs(i - j) in (0, 1) or {i, j} == {0, len(coordinates) - 1}: continue
            if _segments_intersect(start, end, coordinates[j], coordinates[(j + 1) % len(coordinates)]):
                raise BoundaryValidationError("Boundary sides intersect; correct the point order before submitting.")
    area = _area(coordinates, crs)
    if area <= 0:
        raise BoundaryValidationError("Boundary points must form an area, not a line.")
    warnings = []
    if area < 1: warnings.append("Calculated area is below 1 m²; check the coordinate precision and CRS.")
    if area > 10_000_000: warnings.append("Calculated area exceeds 10 km²; check the coordinate order and CRS.")
    geometry = {"type": "Polygon", "coordinates": [[list(point) for point in coordinates + [coordinates[0]]]]}
    return {
        "crs": crs, "datum": str(datum or "").strip(), "points": canonical,
        "geometry": geometry, "area_sqm": Decimal(str(round(area, 4))), "warnings": warnings,
    }
