import io
import json
import zipfile

import pytest
import shapefile
from openpyxl import Workbook
from pyproj import CRS

from app.datasets.parsers import DatasetParseError, parse_dataset


def test_geojson_crs_is_detected_transformed_and_statistics_are_returned(tmp_path):
    path = tmp_path / "projected.geojson"
    path.write_text(json.dumps({"type": "Feature", "properties": {"hole": "DH-1"},
                                "geometry": {"type": "Point", "coordinates": [111319.4908, 111325.1429]}}),
                    encoding="utf-8")
    data, metadata = parse_dataset(path, ".geojson", source_crs="EPSG:3857")
    point = data["geojson"]["features"][0]["geometry"]["coordinates"]
    assert point == pytest.approx([1, 1], abs=1e-5)
    assert metadata["source_crs"] == "EPSG:3857"
    assert metadata["normalized_crs"] == "EPSG:4326"
    assert metadata["feature_count"] == 1


def test_csv_coordinates_preserve_rows_and_report_invalid_coordinates(tmp_path):
    path = tmp_path / "collars.csv"
    path.write_text("hole,longitude,latitude,depth\nDH-1,77.2,28.6,100\nDH-2,bad,28.7,120\n", encoding="utf-8")
    data, metadata = parse_dataset(path, ".csv")
    assert data["kind"] == "table"
    assert len(data["records"]) == 2
    assert len(data["geojson"]["features"]) == 1
    assert metadata["row_count"] == 2
    assert metadata["invalid_coordinate_count"] == 1
    assert metadata["numeric_statistics"]["depth"]["max"] == 120


def test_excel_and_shapefile_zip_are_parsed_without_extracting_uploaded_paths(tmp_path):
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["name", "lon", "lat"])
    sheet.append(["sample", 77.1, 28.4])
    excel_path = tmp_path / "samples.xlsx"
    workbook.save(excel_path)
    excel, excel_metadata = parse_dataset(excel_path, ".xlsx")
    assert excel["records"][0]["name"] == "sample"
    assert excel_metadata["feature_count"] == 1

    shapefile_dir = tmp_path / "shape"
    shapefile_dir.mkdir()
    base = shapefile_dir / "collars"
    writer = shapefile.Writer(str(base))
    writer.field("name", "C")
    writer.point(77.0, 28.0)
    writer.record("DH-1")
    writer.close()
    (shapefile_dir / "collars.prj").write_text(CRS.from_epsg(4326).to_wkt(), encoding="utf-8")
    archive_path = tmp_path / "collars.zip"
    with zipfile.ZipFile(archive_path, "w") as archive:
        for component in shapefile_dir.iterdir():
            archive.write(component, component.name)
    normalized, shape_metadata = parse_dataset(archive_path, ".zip")
    assert normalized["geojson"]["features"][0]["properties"]["name"] == "DH-1"
    assert shape_metadata["geometry_types"] == {"Point": 1}


def test_kml_and_zip_safety_and_unsupported_raster(tmp_path):
    kml_path = tmp_path / "boundary.kml"
    kml_path.write_text("""<?xml version="1.0"?><kml xmlns="http://www.opengis.net/kml/2.2"><Placemark>
      <name>Area</name><Polygon><outerBoundaryIs><LinearRing><coordinates>
      77,28 77.01,28 77.01,28.01 77,28.01 77,28
      </coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark></kml>""", encoding="utf-8")
    kml, metadata = parse_dataset(kml_path, ".kml")
    assert kml["geojson"]["features"][0]["properties"]["name"] == "Area"
    assert metadata["geometry_types"] == {"Polygon": 1}

    unsafe_zip = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(unsafe_zip, "w") as archive:
        archive.writestr("../outside.shp", b"bad")
    with pytest.raises(DatasetParseError, match="unsafe"):
        parse_dataset(unsafe_zip, ".zip")

    raster_path = tmp_path / "surface.tif"
    raster_path.write_bytes(b"not a raster")
    with pytest.raises(DatasetParseError, match="Supported formats"):
        parse_dataset(raster_path, ".tif")


def test_geojson_rejects_open_polygon_rings(tmp_path):
    path = tmp_path / "open.geojson"
    path.write_text(json.dumps({"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1]]]}),
                    encoding="utf-8")
    with pytest.raises(DatasetParseError, match="must be closed"):
        parse_dataset(path, ".geojson")
