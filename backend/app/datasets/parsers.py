"""Bounded, non-extracting parsers that normalize vector/tabular uploads."""

from __future__ import annotations

import csv
import io
import json
import math
import re
from statistics import mean
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

import shapefile
from openpyxl import load_workbook
from pyproj import CRS, Transformer
from shapely.geometry import mapping, shape
from shapely.ops import transform as transform_geometry

from app.geospatial.tools import geojson_quality


MAX_ROWS = 100_000
MAX_FEATURES = 100_000
MAX_UNCOMPRESSED_ZIP_BYTES = 512 * 1024 * 1024
MAX_ZIP_MEMBERS = 2_000


class DatasetParseError(ValueError):
    """Safe, user-displayable error while validating an uploaded dataset."""


def parse_dataset(path: Path, extension: str, *, source_crs: str | None = None,
                  sheet_name: str | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    extension = extension.lower()
    if extension in {".geojson", ".json"}:
        data, metadata = _parse_geojson(path.read_bytes(), source_crs)
    elif extension == ".csv":
        data, metadata = _parse_csv(path.read_bytes(), source_crs)
    elif extension == ".kml":
        data, metadata = _parse_kml(path.read_bytes())
    elif extension == ".zip":
        data, metadata = _parse_shapefile_zip(path.read_bytes())
    elif extension in {".xlsx", ".xlsm"}:
        data, metadata = _parse_excel(path.read_bytes(), source_crs, sheet_name)
    else:
        raise DatasetParseError("Unsupported file format. Supported formats: GeoJSON, CSV, KML, Shapefile ZIP, and XLSX.")
    metadata["format"] = _extension_format(extension)
    return data, metadata


def _parse_geojson(raw: bytes, requested_crs: str | None) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        source = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DatasetParseError(f"Invalid UTF-8 GeoJSON: {exc}") from exc
    detected_crs = requested_crs or _legacy_geojson_crs(source) or "EPSG:4326"
    collection = _as_feature_collection(source)
    features = collection["features"]
    normalized, crs_label = _normalize_features(features, detected_crs)
    return _geojson_data(normalized), _spatial_metadata(normalized, crs_label, features_in=len(features))


def _parse_csv(raw: bytes, requested_crs: str | None) -> tuple[dict[str, Any], dict[str, Any]]:
    try:
        stream = io.StringIO(raw.decode("utf-8-sig", errors="strict"), newline="")
        reader = csv.DictReader(stream)
        columns = reader.fieldnames
        if not columns or any(not column for column in columns):
            raise DatasetParseError("CSV must have a single header row with non-empty column names.")
        if len(columns) != len(set(columns)):
            raise DatasetParseError("CSV column names must be unique.")
        records: list[dict[str, Any]] = []
        for index, row in enumerate(reader):
            if index >= MAX_ROWS:
                raise DatasetParseError(f"CSV row limit is {MAX_ROWS}.")
            if None in row:
                raise DatasetParseError(f"CSV row {index + 2} contains more values than the header.")
            records.append({key: _scalar(value) for key, value in row.items()})
    except UnicodeDecodeError as exc:
        raise DatasetParseError("CSV must be UTF-8 encoded.") from exc
    except csv.Error as exc:
        raise DatasetParseError(f"Invalid CSV: {exc}") from exc
    return _table_data(columns, records, requested_crs)


def _parse_excel(raw: bytes, requested_crs: str | None,
                 sheet_name: str | None) -> tuple[dict[str, Any], dict[str, Any]]:
    archive = _validate_zip(raw)
    archive.close()
    try:
        workbook = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception as exc:
        raise DatasetParseError(f"Unable to read Excel workbook: {exc}") from exc
    try:
        if sheet_name and sheet_name not in workbook.sheetnames:
            raise DatasetParseError(f"Worksheet {sheet_name!r} was not found.")
        worksheet = workbook[sheet_name] if sheet_name else workbook.active
        rows = worksheet.iter_rows(values_only=True)
        header_row = next(rows, None)
        if not header_row:
            raise DatasetParseError("Excel worksheet is empty.")
        columns = [str(value).strip() if value is not None else "" for value in header_row]
        while columns and not columns[-1]:
            columns.pop()
        if not columns or any(not name for name in columns):
            raise DatasetParseError("Excel data must begin with a header row without blank column names.")
        if len(columns) != len(set(columns)):
            raise DatasetParseError("Excel column names must be unique.")
        records = []
        for index, values in enumerate(rows):
            if index >= MAX_ROWS:
                raise DatasetParseError(f"Excel row limit is {MAX_ROWS}.")
            values = list(values[:len(columns)])
            values.extend([None] * (len(columns) - len(values)))
            if all(value is None for value in values):
                continue
            records.append({key: _scalar(value) for key, value in zip(columns, values, strict=True)})
        data, metadata = _table_data(columns, records, requested_crs)
        metadata["sheet_name"] = worksheet.title
        metadata["sheet_names"] = workbook.sheetnames
        return data, metadata
    finally:
        workbook.close()


def _parse_shapefile_zip(raw: bytes) -> tuple[dict[str, Any], dict[str, Any]]:
    archives = _validate_zip(raw)
    by_suffix: dict[str, list[zipfile.ZipInfo]] = {}
    for info in archives.infos:
        suffix = Path(info.filename).suffix.lower()
        if suffix:
            by_suffix.setdefault(suffix, []).append(info)
    for required in (".shp", ".shx", ".dbf", ".prj"):
        if len(by_suffix.get(required, [])) != 1:
            raise DatasetParseError(f"Shapefile ZIP must contain exactly one {required} file (including .prj CRS metadata).")
    shp_info, shx_info, dbf_info, prj_info = (by_suffix[suffix][0] for suffix in (".shp", ".shx", ".dbf", ".prj"))
    bases = {Path(info.filename).stem.lower() for info in (shp_info, shx_info, dbf_info, prj_info)}
    if len(bases) != 1:
        raise DatasetParseError("Shapefile components must share the same base filename.")
    reader = None
    try:
        prj_data = archives.extract(prj_info)
        if len(prj_data) > 1_000_000:
            raise DatasetParseError("Shapefile .prj coordinate reference metadata is too large.")
        source_crs = CRS.from_wkt(prj_data.decode("utf-8-sig"))
        encoding = "utf-8"
        if by_suffix.get(".cpg"):
            encoding = archives.extract(by_suffix[".cpg"][0]).decode("ascii", errors="ignore").strip() or encoding
            "".encode(encoding)
        reader = shapefile.Reader(
            shp=io.BytesIO(archives.extract(shp_info)),
            shx=io.BytesIO(archives.extract(shx_info)),
            dbf=io.BytesIO(archives.extract(dbf_info)), encoding=encoding,
        )
        features = []
        for index, shape_record in enumerate(reader.iterShapeRecords()):
            if index >= MAX_FEATURES:
                raise DatasetParseError(f"Shapefile feature limit is {MAX_FEATURES}.")
            geometry = shape_record.shape.__geo_interface__
            properties = {field[0]: _scalar(value) for field, value in zip(reader.fields[1:], shape_record.record, strict=True)}
            features.append({"type": "Feature", "geometry": geometry, "properties": properties})
    except DatasetParseError:
        raise
    except Exception as exc:
        raise DatasetParseError(f"Unable to read shapefile ZIP: {exc}") from exc
    finally:
        if reader is not None:
            reader.close()
        archives.close()
    if not features:
        raise DatasetParseError("Shapefile contains no features.")
    normalized, label = _normalize_features(features, source_crs.to_string())
    return _geojson_data(normalized), _spatial_metadata(normalized, label, features_in=len(features))


class _ValidatedZip:
    def __init__(self, raw: bytes):
        self._file = zipfile.ZipFile(io.BytesIO(raw))
        self.infos = [item for item in self._file.infolist() if not item.is_dir()]

    def extract(self, info: zipfile.ZipInfo) -> bytes:
        return self._file.read(info)

    def close(self) -> None:
        self._file.close()

    def __del__(self):
        archive = getattr(self, "_file", None)
        if archive is not None:
            archive.close()


def _validate_zip(raw: bytes) -> _ValidatedZip:
    try:
        archive = _ValidatedZip(raw)
    except (zipfile.BadZipFile, OSError) as exc:
        raise DatasetParseError("Uploaded ZIP file is invalid.") from exc
    try:
        if len(archive.infos) > MAX_ZIP_MEMBERS:
            raise DatasetParseError(f"ZIP archive may contain at most {MAX_ZIP_MEMBERS} files.")
        if sum(info.file_size for info in archive.infos) > MAX_UNCOMPRESSED_ZIP_BYTES:
            raise DatasetParseError("ZIP expanded contents exceed the 512 MiB processing limit.")
        for info in archive.infos:
            member_path = Path(info.filename)
            if member_path.is_absolute() or ".." in member_path.parts:
                raise DatasetParseError("ZIP contains an unsafe file path.")
            if info.flag_bits & 0x1:
                raise DatasetParseError("Encrypted ZIP archives are not supported.")
    except Exception:
        archive.close()
        raise
    return archive


def _table_data(columns: list[str], records: list[dict[str, Any]], requested_crs: str | None):
    normalized_columns = {name.casefold().strip(): name for name in columns}
    lon_name = next((normalized_columns[key] for key in ("longitude", "lon", "long") if key in normalized_columns), None)
    lat_name = next((normalized_columns[key] for key in ("latitude", "lat") if key in normalized_columns), None)
    x_name = normalized_columns.get("x")
    y_name = normalized_columns.get("y")
    coordinate_names = (lon_name, lat_name) if lon_name and lat_name else (x_name, y_name) if x_name and y_name else None
    source_crs = requested_crs
    warnings: list[str] = []
    features = []
    invalid_coordinate_count = 0
    if coordinate_names:
        x_field, y_field = coordinate_names
        if not source_crs:
            if x_field.casefold().strip() in {"lon", "long", "longitude"}:
                source_crs = "EPSG:4326"
            else:
                warnings.append("x/y columns found, but the source CRS was not provided; coordinates were not spatially normalized.")
        if source_crs:
            try:
                source = CRS.from_user_input(source_crs)
            except Exception as exc:
                raise DatasetParseError(f"Invalid source CRS: {exc}") from exc
            for index, record in enumerate(records):
                try:
                    x, y = float(record[x_field]), float(record[y_field])
                    if not math.isfinite(x) or not math.isfinite(y):
                        raise ValueError
                    transformer = Transformer.from_crs(source, CRS.from_epsg(4326), always_xy=True)
                    longitude, latitude = transformer.transform(x, y)
                    if not (-180 <= longitude <= 180 and -90 <= latitude <= 90):
                        raise ValueError
                except (ValueError, TypeError, OverflowError):
                    invalid_coordinate_count += 1
                    continue
                properties = {key: value for key, value in record.items() if key not in coordinate_names}
                features.append({"type": "Feature", "id": str(index),
                                 "geometry": {"type": "Point", "coordinates": [longitude, latitude]},
                                 "properties": properties})
            if invalid_coordinate_count:
                warnings.append(f"{invalid_coordinate_count} rows with invalid coordinates were excluded from normalized spatial features.")
    data: dict[str, Any] = {"kind": "table", "columns": columns, "records": records}
    if features:
        collection = {"type": "FeatureCollection", "features": features}
        quality = geojson_quality(collection)
        if not quality.valid:
            raise DatasetParseError("Normalized table coordinates failed validation: " + "; ".join(quality.issues[:5]))
        data["geojson"] = collection
        bbox = _bbox(collection)
        geometry_types = {"Point": len(features)}
        normalized_crs = "EPSG:4326"
    else:
        bbox = None
        geometry_types = {}
        normalized_crs = None
    metadata = {
        "source_crs": source_crs,
        "normalized_crs": normalized_crs,
        "row_count": len(records),
        "feature_count": len(features),
        "invalid_coordinate_count": invalid_coordinate_count,
        "columns": columns,
        "geometry_types": geometry_types,
        "bbox_wgs84": bbox,
        "warnings": warnings,
        "coordinate_columns": list(coordinate_names) if coordinate_names else [],
        "numeric_statistics": _numeric_statistics(columns, records),
        "missing_values_by_column": {column: sum(record.get(column) is None or record.get(column) == ""
                                                  for record in records) for column in columns},
    }
    return data, metadata


def _normalize_features(features: list[dict[str, Any]], source_crs: str) -> tuple[dict[str, Any], str]:
    if not features:
        raise DatasetParseError("No spatial features were found.")
    if len(features) > MAX_FEATURES:
        raise DatasetParseError(f"Feature limit is {MAX_FEATURES}.")
    try:
        source = CRS.from_user_input(source_crs)
        target = CRS.from_epsg(4326)
        transformer = Transformer.from_crs(source, target, always_xy=True)
    except Exception as exc:
        raise DatasetParseError(f"Invalid coordinate reference system: {exc}") from exc
    normalized = []
    for index, feature in enumerate(features):
        if not isinstance(feature, dict) or feature.get("type") != "Feature":
            raise DatasetParseError(f"Feature {index} is not a GeoJSON Feature.")
        geometry_data = feature.get("geometry")
        if not isinstance(geometry_data, dict):
            raise DatasetParseError(f"Feature {index} has no geometry.")
        try:
            _validate_closed_rings(geometry_data)
            geometry = shape(geometry_data)
            if geometry.is_empty or not geometry.is_valid:
                raise ValueError("geometry is empty or topologically invalid")
            if not source.equals(target):
                geometry = transform_geometry(transformer.transform, geometry)
            if geometry.is_empty or not geometry.is_valid:
                raise ValueError("transformed geometry is empty or topologically invalid")
            props = feature.get("properties")
            if props is not None and not isinstance(props, dict):
                raise ValueError("properties must be an object or null")
            normalized.append({"type": "Feature", "geometry": mapping(geometry),
                               "properties": props or {}, **({"id": feature["id"]} if "id" in feature else {})})
        except (TypeError, ValueError, KeyError) as exc:
            raise DatasetParseError(f"Feature {index} is invalid: {exc}") from exc
    collection = {"type": "FeatureCollection", "features": normalized}
    quality = geojson_quality(collection)
    if not quality.valid:
        raise DatasetParseError("GeoJSON validation failed: " + "; ".join(quality.issues[:5]))
    return collection, source.to_string()


def _parse_kml(raw: bytes) -> tuple[dict[str, Any], dict[str, Any]]:
    upper = raw.upper()
    if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
        raise DatasetParseError("KML document type and entity declarations are not allowed.")
    try:
        root = ElementTree.fromstring(raw)
    except ElementTree.ParseError as exc:
        raise DatasetParseError(f"Invalid KML XML: {exc}") from exc
    features = []
    for placemark in (node for node in root.iter() if _local(node.tag) == "Placemark"):
        properties: dict[str, Any] = {}
        for child in placemark:
            tag = _local(child.tag)
            if tag in {"name", "description"} and child.text:
                properties[tag] = child.text.strip()
            elif tag == "ExtendedData":
                for data_node in child.iter():
                    if _local(data_node.tag) in {"Data", "SimpleData"}:
                        name = data_node.get("name")
                        value = next((sub.text for sub in data_node if _local(sub.tag) == "value"), data_node.text)
                        if name and value is not None:
                            properties[name] = value.strip()
        geometries = [parse_geometry(node) for node in placemark
                      if _local(node.tag) in {"Point", "LineString", "Polygon", "MultiGeometry"}]
        for geometry in geometries:
            if geometry is not None:
                features.append({"type": "Feature", "geometry": geometry, "properties": properties})
    if not features:
        raise DatasetParseError("KML contains no supported Point, LineString, or Polygon placemarks.")
    normalized, crs_label = _normalize_features(features, "EPSG:4326")
    return _geojson_data(normalized), _spatial_metadata(normalized, crs_label, features_in=len(features))


def parse_geometry(element: ElementTree.Element) -> dict[str, Any] | None:
    kind = _local(element.tag)
    if kind == "Point":
        return {"type": "Point", "coordinates": _kml_coordinate(_child_text(element, "coordinates"))}
    if kind == "LineString":
        coordinates = _kml_coordinates(_child_text(element, "coordinates"))
        if len(coordinates) < 2:
            raise DatasetParseError("KML LineString requires at least two coordinates.")
        return {"type": "LineString", "coordinates": coordinates}
    if kind == "Polygon":
        rings = []
        for ring_tag in ("outerBoundaryIs", "innerBoundaryIs"):
            for boundary in (node for node in element if _local(node.tag) == ring_tag):
                ring_node = next((node for node in boundary.iter() if _local(node.tag) == "coordinates"), None)
                if ring_node is not None:
                    rings.append(_kml_coordinates(ring_node.text or ""))
        if not rings or len(rings[0]) < 4:
            raise DatasetParseError("KML Polygon requires a closed outer ring with at least four positions.")
        return {"type": "Polygon", "coordinates": rings}
    if kind == "MultiGeometry":
        parts = [parse_geometry(child) for child in element
                 if _local(child.tag) in {"Point", "LineString", "Polygon", "MultiGeometry"}]
        parts = [part for part in parts if part is not None]
        return {"type": "GeometryCollection", "geometries": parts} if parts else None
    return None


def _child_text(node: ElementTree.Element, name: str) -> str:
    found = next((child for child in node.iter() if _local(child.tag) == name), None)
    if found is None or not found.text:
        raise DatasetParseError(f"KML {name} element is missing coordinates.")
    return found.text


def _kml_coordinates(value: str) -> list[list[float]]:
    coordinates = [_kml_coordinate(part) for part in re.split(r"\s+", value.strip()) if part]
    return coordinates


def _kml_coordinate(value: str) -> list[float]:
    try:
        position = [float(number) for number in value.strip().split(",")[:2]]
        if len(position) != 2 or not all(math.isfinite(number) for number in position):
            raise ValueError
        return position
    except ValueError as exc:
        raise DatasetParseError("KML coordinates must contain finite longitude,latitude values.") from exc


def _as_feature_collection(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DatasetParseError("GeoJSON root must be an object.")
    kind = value.get("type")
    if kind == "FeatureCollection" and isinstance(value.get("features"), list):
        return value
    if kind == "Feature":
        return {"type": "FeatureCollection", "features": [value]}
    if kind in {"Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon", "GeometryCollection"}:
        return {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": value, "properties": {}}]}
    raise DatasetParseError("GeoJSON must be a Geometry, Feature, or FeatureCollection.")


def _legacy_geojson_crs(value: dict[str, Any]) -> str | None:
    crs = value.get("crs")
    if not isinstance(crs, dict):
        return None
    properties = crs.get("properties")
    if isinstance(properties, dict):
        return properties.get("name") or properties.get("href")
    return None


def _validate_closed_rings(geometry: dict[str, Any]) -> None:
    kind = geometry.get("type")
    if kind == "GeometryCollection":
        for part in geometry.get("geometries", []):
            if isinstance(part, dict):
                _validate_closed_rings(part)
        return
    if kind not in {"Polygon", "MultiPolygon"}:
        return
    polygons = [geometry.get("coordinates")] if kind == "Polygon" else geometry.get("coordinates")
    if not isinstance(polygons, list):
        raise DatasetParseError("Polygon coordinates must contain closed linear rings.")
    for polygon in polygons:
        if not isinstance(polygon, list) or not polygon:
            raise DatasetParseError("Polygon must contain at least one linear ring.")
        for ring in polygon:
            if (not isinstance(ring, list) or len(ring) < 4 or
                    not isinstance(ring[0], (list, tuple)) or not isinstance(ring[-1], (list, tuple)) or
                    ring[0] != ring[-1]):
                raise DatasetParseError("Polygon linear rings require at least four positions and must be closed.")


def _geojson_data(collection: dict[str, Any]) -> dict[str, Any]:
    return {"kind": "geojson", "geojson": collection}


def _spatial_metadata(collection: dict[str, Any], source_crs: str, *, features_in: int) -> dict[str, Any]:
    counts = Counter(feature["geometry"]["type"] for feature in collection["features"])
    property_fields = sorted({key for feature in collection["features"]
                              for key in (feature.get("properties") or {})})
    return {
        "source_crs": source_crs,
        "normalized_crs": "EPSG:4326",
        "feature_count": len(collection["features"]),
        "input_feature_count": features_in,
        "geometry_types": dict(counts),
        "bbox_wgs84": _bbox(collection),
        "coordinate_quality": "passed",
        "property_fields": property_fields,
        "warnings": [],
    }


def _numeric_statistics(columns: list[str], records: list[dict[str, Any]]) -> dict[str, dict[str, float | int]]:
    summaries = {}
    for column in columns:
        values = []
        for record in records:
            raw = record.get(column)
            if raw is None or raw == "" or isinstance(raw, bool):
                continue
            try:
                numeric = float(raw)
            except (TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(numeric):
                values.append(numeric)
        if values:
            summaries[column] = {"count": len(values), "min": min(values), "max": max(values),
                                 "mean": mean(values)}
    return summaries


def _bbox(collection: dict[str, Any]) -> list[float] | None:
    geometries = [shape(feature["geometry"]) for feature in collection["features"]]
    geometries = [geometry for geometry in geometries if not geometry.is_empty]
    if not geometries:
        return None
    return [min(item.bounds[0] for item in geometries), min(item.bounds[1] for item in geometries),
            max(item.bounds[2] for item in geometries), max(item.bounds[3] for item in geometries)]


def _scalar(value: Any) -> Any:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _extension_format(extension: str) -> str:
    return {".geojson": "geojson", ".json": "geojson", ".csv": "csv", ".kml": "kml",
            ".zip": "shapefile", ".xlsx": "excel", ".xlsm": "excel"}[extension]
