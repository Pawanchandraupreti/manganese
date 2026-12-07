# Project, Evidence, and Geospatial APIs

Stage 5 mounts authenticated project and geospatial routes in the FastAPI app. All project-scoped reads require project ownership or membership. Owners and `editor` members can write; `viewer` members are read-only. Project deletion is owner-only and is rejected while project records or memberships remain, so it cannot orphan evidence.

## Project and evidence routes

| Method | Route | Purpose |
| --- | --- | --- |
| `POST`, `GET` | `/api/v1/projects` | Create a project; list projects the user owns or can access |
| `GET`, `PATCH`, `DELETE` | `/api/v1/projects/{project_id}` | Project detail, update, and guarded deletion |
| `GET` | `/api/v1/projects/{project_id}/summary` | Persisted counts for areas, datasets, collars, samples, and layers |
| `POST`, `GET` | `/api/v1/projects/{project_id}/datasets` | Upload and list datasets |
| `GET`, `DELETE` | `/api/v1/datasets/{dataset_id}` | Dataset processing state and deletion |
| `GET` | `/api/v1/datasets/{dataset_id}/data` | Normalized GeoJSON or tabular records after processing |
| `GET` | `/api/v1/datasets/{dataset_id}/original` | Download the retained original upload |
| `POST`, `GET` | `/api/v1/projects/{project_id}/mining-areas` | Create and list validated polygon boundaries |
| `GET`, `PATCH`, `DELETE` | `/api/v1/mining-areas/{area_id}` | Mining-area CRUD; area is computed in a local equal-area CRS |
| `POST`, `GET` | `/api/v1/projects/{project_id}/spatial-layers` | Create and list validated GeoJSON layers |
| `GET`, `PATCH`, `DELETE` | `/api/v1/spatial-layers/{layer_id}` | Spatial-layer CRUD and visibility/style updates |
| `POST` | `/api/v1/projects/{project_id}/geospatial/analyze` | Run the structured geospatial agent on supplied evidence |
| `POST`, `GET` | `/api/v1/projects/{project_id}/drill-holes` | Create and list drill-hole collars |
| `GET`, `PATCH`, `DELETE` | `/api/v1/drill-holes/{drill_hole_id}` | Drill-hole CRUD; deletion requires no remaining samples |
| `POST`, `GET` | `/api/v1/drill-holes/{drill_hole_id}/samples` | Create and list interval assay records |
| `GET`, `PATCH`, `DELETE` | `/api/v1/samples/{sample_id}` | Geological sample CRUD |

All domain routes in this inventory require a bearer token. Health and authentication routes are defined separately.

## Upload formats and processing

Supported vector/table uploads are GeoJSON (`.geojson`, `.json`), UTF-8 CSV, KML, Shapefile ZIP, and Excel (`.xlsx`, `.xlsm`). The default upload limit is 100 MiB and is configurable through `MAX_UPLOAD_SIZE_MB` (1–2048 MiB). ZIP parsing does not extract archive members; it rejects unsafe paths, encrypted archives, excessive members, and expanded contents above 512 MiB. Shapefile ZIPs must include matching `.shp`, `.shx`, `.dbf`, and `.prj` files so coordinates can be interpreted safely. CSV/Excel tables are capped at 100,000 rows; spatial files at 100,000 features.

Uploads are stored under `UPLOAD_DIR/{project_id}/{dataset_id}/` with a generated original filename. The submitted filename is retained as metadata. The original bytes remain available until the dataset is deleted. Processing runs asynchronously and exposes `processing`, `ready`, or `error` state. On application startup, persisted `processing` rows are resumed; graceful shutdown waits for active parsers to finish. A successful parser writes an atomic normalized JSON artifact and stores its relative path in dataset metadata. Failed parsing preserves the original and records a user-readable processing error.

GeoJSON follows RFC 7946 WGS84 by default; a legacy GeoJSON CRS or an explicit `source_crs` upload field can identify another source CRS. KML is interpreted as WGS84. Shapefile CRS comes from `.prj`. CSV/Excel longitude/latitude column pairs default to WGS84; `x`/`y` columns require `source_crs`. Coordinates are transformed to WGS84 and checked for finite values, valid ranges, empty geometry, and invalid polygon topology. Tables without usable coordinate columns remain available as tabular normalized data. Numeric summaries, row/feature counts, missing-value counts, geometry types, property fields, coordinate quality, and bounding boxes are included where applicable.

Raster formats are not accepted yet. They return `415 Unsupported Media Type`; raster processing will need a dedicated raster library and metadata policy before the format can be safely enabled.

## Dependencies and verification

PyShp parses zipped shapefile components and openpyxl reads workbook sheets; both are pinned in `backend/requirements.txt`. KML and CSV use Python's standard library, and CRS normalization uses the existing PyProj/Shapely dependencies. Run `python -m pytest -q` from `backend/` to test ingestion parsers, API authorization, CRUD, normalization, file preservation, and error states.
