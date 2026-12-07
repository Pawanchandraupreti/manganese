"""Validated spatial operations using WGS84 input and local metric projections."""

from __future__ import annotations

from collections import Counter
from math import hypot, isfinite
from statistics import mean
from typing import Any

from pydantic import BaseModel, Field
from pyproj import CRS, Transformer
from shapely.geometry import Point, shape, mapping
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform as transform_geometry, unary_union

from app.analytical_tools.base import AnalyticalModel, ToolOutcome, ToolProvenance


class Coordinate(AnalyticalModel):
    longitude: float = Field(ge=-180, le=180)
    latitude: float = Field(ge=-90, le=90)


class PolygonAreaInput(AnalyticalModel):
    geojson: dict[str, Any]


class PolygonAreaOutput(AnalyticalModel):
    area_m2: float
    area_km2: float
    bbox_wgs84: list[float]
    projected_crs: str


class DistanceInput(AnalyticalModel):
    start: Coordinate
    end: Coordinate


class DistanceOutput(AnalyticalModel):
    distance_m: float
    projected_crs: str


class PointInPolygonInput(AnalyticalModel):
    point: Coordinate
    polygon: dict[str, Any]


class PointInPolygonOutput(AnalyticalModel):
    contained: bool
    boundary_included: bool = True


class TransformGeoJSONInput(AnalyticalModel):
    geojson: dict[str, Any]
    source_crs: str = "EPSG:4326"
    target_crs: str = "EPSG:4326"


class TransformGeoJSONOutput(AnalyticalModel):
    geojson: dict[str, Any]
    source_crs: str
    target_crs: str
    feature_count: int
    geometry_types: dict[str, int]
    bbox: list[float] | None


class CoordinateQualityInput(AnalyticalModel):
    coordinates: list[Any]


class CoordinateQualityOutput(AnalyticalModel):
    total_count: int
    valid_count: int
    issues: list[dict[str, Any]]


class DrillHoleDistributionInput(AnalyticalModel):
    coordinates: list[Coordinate] = Field(min_length=1)


class DrillHoleDistributionOutput(AnalyticalModel):
    hole_count: int
    mean_nearest_neighbor_m: float | None
    minimum_nearest_neighbor_m: float | None
    maximum_nearest_neighbor_m: float | None
    projected_crs: str


class SpatialClusteringInput(AnalyticalModel):
    coordinates: list[Coordinate] = Field(min_length=1)
    radius_m: float = Field(gt=0)
    minimum_points: int = Field(default=2, ge=1)


class SpatialClusteringOutput(AnalyticalModel):
    labels: list[int]
    cluster_count: int
    noise_count: int
    projected_crs: str


class GeoJSONQualityInput(AnalyticalModel):
    geojson: dict[str, Any]


class GeoJSONQualityOutput(AnalyticalModel):
    valid: bool
    feature_count: int
    geometry_types: dict[str, int]
    issues: list[str]


def validate_coordinate(longitude: float, latitude: float) -> Coordinate:
    """Validate a longitude/latitude pair in WGS84 coordinate order."""
    return Coordinate(longitude=longitude, latitude=latitude)


def _geometry_from_geojson(value: dict[str, Any]) -> BaseGeometry:
    if value.get("type") == "Feature":
        value = value.get("geometry")
    elif value.get("type") == "FeatureCollection":
        features = value.get("features")
        if not isinstance(features, list) or not features:
            raise ValueError("FeatureCollection must contain at least one feature")
        geometries = []
        for feature in features:
            if not isinstance(feature, dict) or feature.get("type") != "Feature":
                raise ValueError("FeatureCollection contains a non-Feature member")
            raw_geometry = feature.get("geometry")
            if not isinstance(raw_geometry, dict):
                raise ValueError("FeatureCollection contains a feature without geometry")
            geometry = _geometry_from_geojson(raw_geometry)
            if geometry.geom_type not in {"Polygon", "MultiPolygon"}:
                raise ValueError("Area calculation requires polygon features only")
            geometries.append(geometry)
        value = mapping(unary_union(geometries))
    if not isinstance(value, dict):
        raise ValueError("Expected a GeoJSON geometry or Feature with a geometry")
    _validate_geojson_polygon_rings(value)
    try:
        geometry = shape(value)
    except (TypeError, ValueError, KeyError) as exc:
        raise ValueError(f"Invalid GeoJSON geometry: {exc}") from exc
    if geometry.is_empty:
        raise ValueError("Geometry must not be empty")
    if not geometry.is_valid:
        raise ValueError("Invalid geometry topology; repair the source geometry before analysis")
    _validate_geojson_positions(value)
    min_x, min_y, max_x, max_y = geometry.bounds
    if min_x < -180 or max_x > 180 or min_y < -90 or max_y > 90:
        raise ValueError("GeoJSON coordinates must be WGS84 longitude/latitude values")
    if _geometry_crosses_antimeridian(value):
        raise ValueError("Geometry crosses the antimeridian; split it before planar analysis")
    return geometry


def _validate_geojson_polygon_rings(value: dict[str, Any]) -> None:
    kind = value.get("type")
    if kind == "GeometryCollection":
        for geometry in value.get("geometries", []):
            if isinstance(geometry, dict):
                _validate_geojson_polygon_rings(geometry)
        return
    if kind not in {"Polygon", "MultiPolygon"}:
        return
    polygons = [value.get("coordinates")] if kind == "Polygon" else value.get("coordinates")
    if not isinstance(polygons, (list, tuple)):
        raise ValueError("Polygon coordinates must contain closed linear rings")
    for polygon in polygons:
        if not isinstance(polygon, (list, tuple)) or not polygon:
            raise ValueError("Polygon must contain at least one linear ring")
        for ring in polygon:
            if (not isinstance(ring, (list, tuple)) or len(ring) < 4 or
                    not isinstance(ring[0], (list, tuple)) or not isinstance(ring[-1], (list, tuple)) or
                    ring[0] != ring[-1]):
                raise ValueError("Polygon linear rings require at least four positions and must be closed")


def _validate_geojson_positions(value: Any) -> None:
    """Reject non-finite and out-of-range coordinates in WGS84 GeoJSON."""
    if isinstance(value, dict):
        if value.get("type") == "GeometryCollection":
            for geometry in value.get("geometries", []):
                _validate_geojson_positions(geometry)
        elif "coordinates" in value:
            _validate_geojson_positions(value["coordinates"])
        return
    if not isinstance(value, (list, tuple)):
        return
    if len(value) >= 2 and isinstance(value[0], (int, float)) and isinstance(value[1], (int, float)):
        longitude, latitude = float(value[0]), float(value[1])
        if not isfinite(longitude) or not isfinite(latitude):
            raise ValueError("GeoJSON coordinates must be finite numbers")
        if not -180 <= longitude <= 180 or not -90 <= latitude <= 90:
            raise ValueError("GeoJSON coordinates must be WGS84 longitude/latitude values")
        return
    for item in value:
        _validate_geojson_positions(item)


def _crosses_antimeridian(value: Any) -> bool:
    """Reject unsplit segments that would span most of the world in a planar CRS."""
    if not isinstance(value, (list, tuple)):
        return False
    if len(value) >= 2 and all(isinstance(v, (int, float)) for v in value[:2]):
        return False
    if value and isinstance(value[0], (list, tuple)) and len(value[0]) >= 2:
        for left, right in zip(value, value[1:]):
            if (
                isinstance(left, (list, tuple))
                and isinstance(right, (list, tuple))
                and len(left) >= 2
                and len(right) >= 2
                and all(isinstance(v, (int, float)) for v in (*left[:2], *right[:2]))
                and abs(float(left[0]) - float(right[0])) > 180
            ):
                return True
    return any(_crosses_antimeridian(item) for item in value)


def _geometry_crosses_antimeridian(value: dict[str, Any]) -> bool:
    if value.get("type") == "GeometryCollection":
        return any(_geometry_crosses_antimeridian(geometry)
                   for geometry in value.get("geometries", []) if isinstance(geometry, dict))
    return _crosses_antimeridian(value.get("coordinates"))


def _local_crs(longitude: float, latitude: float, projection: str) -> CRS:
    if projection not in {"laea", "aeqd"}:
        raise ValueError("Unsupported local projection")
    return CRS.from_proj4(
        f"+proj={projection} +lat_0={latitude:.10f} +lon_0={longitude:.10f} "
        "+datum=WGS84 +units=m +no_defs +type=crs"
    )


def _projected_geometry(geometry: BaseGeometry, projection: str = "laea") -> tuple[BaseGeometry, CRS]:
    center = geometry.representative_point()
    projected_crs = _local_crs(center.x, center.y, projection)
    transformer = Transformer.from_crs("EPSG:4326", projected_crs, always_xy=True)
    return transform_geometry(transformer.transform, geometry), projected_crs


def polygon_area(geojson: dict[str, Any]) -> PolygonAreaOutput:
    geometry = _geometry_from_geojson(geojson)
    if geometry.geom_type not in {"Polygon", "MultiPolygon"}:
        raise ValueError("Area calculation requires a Polygon or MultiPolygon")
    projected, crs = _projected_geometry(geometry, "laea")
    area_m2 = abs(float(projected.area))
    return PolygonAreaOutput(
        area_m2=area_m2,
        area_km2=area_m2 / 1_000_000,
        bbox_wgs84=list(geometry.bounds),
        projected_crs=crs.to_string(),
    )


def distance_m(start: Coordinate, end: Coordinate) -> tuple[float, str]:
    """Calculate point distance in a local azimuthal equidistant CRS."""
    lon1, lat1 = start.longitude, start.latitude
    lon2, lat2 = end.longitude, end.latitude
    if abs(lon1 - lon2) > 180:
        raise ValueError("Distance endpoints span the antimeridian; split/recenter the analysis")
    center_lon = (lon1 + lon2) / 2
    center_lat = (lat1 + lat2) / 2
    crs = _local_crs(center_lon, center_lat, "aeqd")
    transformer = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    x1, y1 = transformer.transform(lon1, lat1)
    x2, y2 = transformer.transform(lon2, lat2)
    return hypot(x2 - x1, y2 - y1), crs.to_string()


def point_in_polygon(point: Coordinate, polygon_geojson: dict[str, Any]) -> bool:
    polygon = _geometry_from_geojson(polygon_geojson)
    if polygon.geom_type not in {"Polygon", "MultiPolygon"}:
        raise ValueError("Point-in-polygon requires a Polygon or MultiPolygon")
    return bool(polygon.covers(Point(point.longitude, point.latitude)))


def _feature_geometries(value: dict[str, Any]) -> list[tuple[dict[str, Any] | None, dict[str, Any] | None]]:
    """Return (feature metadata, geometry) pairs for a GeoJSON object."""
    kind = value.get("type")
    if kind == "FeatureCollection":
        features = value.get("features")
        if not isinstance(features, list):
            raise ValueError("FeatureCollection must contain a features array")
        pairs = []
        for feature in features:
            if not isinstance(feature, dict) or feature.get("type") != "Feature":
                raise ValueError("FeatureCollection contains a non-Feature member")
            geometry = feature.get("geometry")
            pairs.append((feature, geometry if isinstance(geometry, dict) else None))
        return pairs
    if kind == "Feature":
        geometry = value.get("geometry")
        return [(value, geometry if isinstance(geometry, dict) else None)]
    return [(None, value)]


def transform_geojson(geojson: dict[str, Any], source_crs: str, target_crs: str) -> TransformGeoJSONOutput:
    try:
        transformer = Transformer.from_crs(CRS.from_user_input(source_crs), CRS.from_user_input(target_crs), always_xy=True)
    except Exception as exc:
        raise ValueError(f"Invalid coordinate reference system: {exc}") from exc

    geometry_counts: Counter[str] = Counter()
    transformed_pairs: list[tuple[dict[str, Any] | None, dict[str, Any] | None]] = []
    transformed_geometries: list[BaseGeometry] = []
    source = CRS.from_user_input(source_crs)
    is_wgs84 = source.equals(CRS.from_epsg(4326))
    for feature, raw_geometry in _feature_geometries(geojson):
        if raw_geometry is None:
            transformed_pairs.append((feature, None))
            continue
        try:
            geom = shape(raw_geometry)
            if geom.is_empty or not geom.is_valid:
                raise ValueError("Geometry is empty or topologically invalid")
            if is_wgs84:
                _validate_geojson_positions(raw_geometry)
            converted = transform_geometry(transformer.transform, geom)
        except (TypeError, ValueError, KeyError) as exc:
            raise ValueError(f"Unable to transform GeoJSON geometry: {exc}") from exc
        geometry_counts[converted.geom_type] += 1
        transformed_geometries.append(converted)
        transformed_pairs.append((feature, mapping(converted)))

    if geojson.get("type") == "FeatureCollection":
        normalized = dict(geojson)
        normalized["features"] = [
            {**feature, "geometry": geometry} for feature, geometry in transformed_pairs if feature is not None
        ]
    elif geojson.get("type") == "Feature":
        feature, geometry = transformed_pairs[0]
        normalized = {**(feature or {}), "geometry": geometry}
    else:
        _, geometry = transformed_pairs[0]
        normalized = geometry or {}

    bounds = None
    if transformed_geometries:
        min_x = min(g.bounds[0] for g in transformed_geometries)
        min_y = min(g.bounds[1] for g in transformed_geometries)
        max_x = max(g.bounds[2] for g in transformed_geometries)
        max_y = max(g.bounds[3] for g in transformed_geometries)
        bounds = [min_x, min_y, max_x, max_y]
    return TransformGeoJSONOutput(
        geojson=normalized,
        source_crs=source.to_string(),
        target_crs=CRS.from_user_input(target_crs).to_string(),
        feature_count=len(transformed_pairs),
        geometry_types=dict(geometry_counts),
        bbox=bounds,
    )


def coordinate_quality(coordinates: list[Any]) -> CoordinateQualityOutput:
    issues: list[dict[str, Any]] = []
    valid_count = 0
    for index, item in enumerate(coordinates):
        try:
            Coordinate.model_validate(item)
            valid_count += 1
        except Exception as exc:
            issues.append({"index": index, "reason": str(exc)})
    return CoordinateQualityOutput(total_count=len(coordinates), valid_count=valid_count, issues=issues)


def drill_hole_distribution(coordinates: list[Coordinate]) -> DrillHoleDistributionOutput:
    if not coordinates:
        raise ValueError("At least one drill-hole coordinate is required")
    if len(coordinates) == 1:
        crs = _local_crs(coordinates[0].longitude, coordinates[0].latitude, "aeqd")
        return DrillHoleDistributionOutput(hole_count=1, mean_nearest_neighbor_m=None,
                                          minimum_nearest_neighbor_m=None, maximum_nearest_neighbor_m=None,
                                          projected_crs=crs.to_string())
    if any(abs(point.longitude - coordinates[0].longitude) > 180 for point in coordinates):
        raise ValueError("Drill-hole set spans the antimeridian; analyze split regions separately")
    center_lon = mean(p.longitude for p in coordinates)
    center_lat = mean(p.latitude for p in coordinates)
    crs = _local_crs(center_lon, center_lat, "aeqd")
    transformer = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    xy = [transformer.transform(p.longitude, p.latitude) for p in coordinates]
    nearest = [min(hypot(x - x2, y - y2) for j, (x2, y2) in enumerate(xy) if i != j)
               for i, (x, y) in enumerate(xy)]
    return DrillHoleDistributionOutput(
        hole_count=len(coordinates),
        mean_nearest_neighbor_m=mean(nearest),
        minimum_nearest_neighbor_m=min(nearest),
        maximum_nearest_neighbor_m=max(nearest),
        projected_crs=crs.to_string(),
    )


def spatial_clusters(coordinates: list[Coordinate], radius_m: float, minimum_points: int = 2) -> SpatialClusteringOutput:
    if not coordinates:
        raise ValueError("At least one coordinate is required")
    if radius_m <= 0 or minimum_points < 1:
        raise ValueError("radius_m must be positive and minimum_points must be at least 1")
    center_lon = mean(p.longitude for p in coordinates)
    center_lat = mean(p.latitude for p in coordinates)
    if any(abs(p.longitude - center_lon) > 180 for p in coordinates):
        raise ValueError("Point set spans the antimeridian; analyze split regions separately")
    crs = _local_crs(center_lon, center_lat, "aeqd")
    transformer = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    xy = [transformer.transform(p.longitude, p.latitude) for p in coordinates]
    neighborhoods = [
        [j for j, (x2, y2) in enumerate(xy) if hypot(x - x2, y - y2) <= radius_m]
        for x, y in xy
    ]
    labels = [0] * len(coordinates)  # 0 = unvisited, -1 = noise, positive = cluster ID
    cluster_id = 0
    for index in range(len(coordinates)):
        if labels[index] != 0:
            continue
        neighbors = neighborhoods[index]
        if len(neighbors) < minimum_points:
            labels[index] = -1
            continue
        cluster_id += 1
        labels[index] = cluster_id
        pending = [n for n in neighbors if n != index]
        queued = set(pending)
        cursor = 0
        while cursor < len(pending):
            candidate = pending[cursor]
            cursor += 1
            if labels[candidate] == -1:
                labels[candidate] = cluster_id
            if labels[candidate] != 0:
                continue
            labels[candidate] = cluster_id
            candidate_neighbors = neighborhoods[candidate]
            if len(candidate_neighbors) >= minimum_points:
                for neighbor in candidate_neighbors:
                    if neighbor not in queued:
                        queued.add(neighbor)
                        pending.append(neighbor)
    return SpatialClusteringOutput(
        labels=labels,
        cluster_count=cluster_id,
        noise_count=sum(label == -1 for label in labels),
        projected_crs=crs.to_string(),
    )


def geojson_quality(geojson: dict[str, Any]) -> GeoJSONQualityOutput:
    issues: list[str] = []
    geometry_counts: Counter[str] = Counter()
    try:
        pairs = _feature_geometries(geojson)
    except ValueError as exc:
        return GeoJSONQualityOutput(valid=False, feature_count=0, geometry_types={}, issues=[str(exc)])
    for index, (_, raw_geometry) in enumerate(pairs):
        if raw_geometry is None:
            issues.append(f"Feature {index} has no geometry")
            continue
        try:
            geometry = _geometry_from_geojson(raw_geometry)
            geometry_counts[geometry.geom_type] += 1
        except ValueError as exc:
            issues.append(f"Feature {index}: {exc}")
    return GeoJSONQualityOutput(
        valid=not issues,
        feature_count=len(pairs),
        geometry_types=dict(geometry_counts),
        issues=issues,
    )


def _outcome(output: BaseModel, method: str, formulas: list[str], input_units: dict[str, str],
             output_units: dict[str, str], inputs: dict[str, Any], assumptions: list[str] | None = None) -> ToolOutcome:
    return ToolOutcome(
        output=output,
        provenance=ToolProvenance(
            method=method,
            formulas=formulas,
            input_units=input_units,
            output_units=output_units,
            assumptions=assumptions or [],
            inputs=inputs,
        ),
    )


def polygon_area_handler(value: PolygonAreaInput) -> ToolOutcome:
    output = polygon_area(value.geojson)
    return _outcome(output, "Shapely planar area in a local WGS84 equal-area projection",
                    ["Area_m2 = absolute(projected_polygon.area)", "Area_km2 = Area_m2 / 1,000,000"],
                    {"geojson": "WGS84 longitude/latitude"}, {"area_m2": "m^2", "area_km2": "km^2"},
                    {"geojson": value.geojson}, ["Input geometry is interpreted as RFC 7946 WGS84 GeoJSON."])


def distance_handler(value: DistanceInput) -> ToolOutcome:
    distance, crs = distance_m(value.start, value.end)
    output = DistanceOutput(distance_m=distance, projected_crs=crs)
    return _outcome(output, "Euclidean distance after local azimuthal-equidistant projection",
                    ["distance_m = hypot(x2 - x1, y2 - y1)"],
                    {"start": "degrees (longitude, latitude)", "end": "degrees (longitude, latitude)"},
                    {"distance_m": "m"}, value.model_dump(), ["Endpoints are projected around their geographic midpoint."])


def point_in_polygon_handler(value: PointInPolygonInput) -> ToolOutcome:
    contained = point_in_polygon(value.point, value.polygon)
    output = PointInPolygonOutput(contained=contained)
    return _outcome(output, "Shapely polygon covers point predicate", ["contained = polygon.covers(point)"],
                    {"point": "WGS84 degrees", "polygon": "WGS84 GeoJSON"}, {"contained": "boolean"},
                    value.model_dump(), ["A point on the polygon boundary counts as contained."])


def coordinate_quality_handler(value: CoordinateQualityInput) -> ToolOutcome:
    output = coordinate_quality(value.coordinates)
    return _outcome(output, "WGS84 coordinate range validation", ["valid if -180 <= longitude <= 180 and -90 <= latitude <= 90"],
                    {"coordinates": "longitude/latitude degrees"}, {"count": "coordinates"},
                    {"coordinates": value.coordinates})


def clustering_handler(value: SpatialClusteringInput) -> ToolOutcome:
    output = spatial_clusters(value.coordinates, value.radius_m, value.minimum_points)
    return _outcome(output, "Deterministic DBSCAN using projected metric distances",
                    ["neighbors(i) = {j | projected_distance(i,j) <= radius_m}",
                     "core point if neighbor_count >= minimum_points"],
                    {"coordinates": "WGS84 degrees", "radius_m": "m"}, {"labels": "cluster IDs (-1 = noise)"},
                    value.model_dump(), ["Distances are calculated in a local azimuthal equidistant CRS.",
                                         "Input order determines stable cluster ID numbering."])


def drill_hole_distribution_handler(value: DrillHoleDistributionInput) -> ToolOutcome:
    output = drill_hole_distribution(value.coordinates)
    return _outcome(output, "Nearest-neighbor statistics in a local metric projection",
                    ["nearest_i = min(distance(i,j)) for j != i", "mean_nearest_neighbor = mean(nearest_i)"],
                    {"coordinates": "WGS84 degrees"}, {"nearest_neighbor": "m"},
                    {"coordinates": [p.model_dump() for p in value.coordinates]},
                    ["This describes spatial spacing only and does not imply geological continuity."])


def transform_geojson_handler(value: TransformGeoJSONInput) -> ToolOutcome:
    output = transform_geojson(value.geojson, value.source_crs, value.target_crs)
    return _outcome(output, "Coordinate transformation using pyproj Transformer.from_crs(always_xy=True)",
                    ["(x_out, y_out) = Transformer(source_crs, target_crs).transform(x_in, y_in)"],
                    {"geojson": value.source_crs}, {"geojson": value.target_crs}, value.model_dump(),
                    ["Coordinates use traditional GIS x/y order (longitude/easting, latitude/northing)."])


def geojson_quality_handler(value: GeoJSONQualityInput) -> ToolOutcome:
    output = geojson_quality(value.geojson)
    return _outcome(output, "GeoJSON structure, coordinate, and topology validation",
                    ["valid = no missing geometries, invalid coordinate ranges, or invalid polygon topology"],
                    {"geojson": "WGS84 longitude/latitude"}, {"valid": "boolean", "feature_count": "features"},
                    {"geojson": value.geojson})
