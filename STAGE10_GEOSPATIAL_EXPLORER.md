# Stage 10 — Geospatial Explorer

## Delivered

- Added a lazy-loaded MapLibre explorer in each project workspace.
- Renders persisted mining area boundaries, saved spatial layers, drill-hole collars with valid coordinates, and selected ready datasets using their normalized GeoJSON output.
- Added layer visibility controls, dataset selection, click popups, selected-feature details, cursor longitude/latitude display, map legend, scale, navigation/zoom controls, fit-to-project and reset actions, overlay refresh, and loading/error/empty states.
- Added deterministic geospatial analysis using the selected persisted mining boundary and persisted drill-hole coordinates, with configurable cluster radius. Results expose backend calculated outputs and inputs separately.
- Added configurable `VITE_MAP_STYLE_URL`; default is OpenFreeMap Liberty style with MapLibre attribution. See `frontend/.env.example`.

## Verification

- `npm run build` passed: TypeScript compilation and production bundle succeed. MapLibre is code-split into a lazy-loaded map chunk; Vite reports that chunk above 500 kB minified (about 1.1 MB, 308 kB gzip).
- Existing backend project/geospatial API and deterministic analytical-tool suites passed: 14 tests.
- `npm audit --audit-level=moderate` passed with zero vulnerabilities.
- Verified UI API paths and response shapes against project mining-area, spatial-layer, dataset-normalization, drill-hole, and geospatial-analysis endpoints.

## Known limits

- Basemap tiles require browser network access to the configured style provider; a visible error and retry state is provided when unavailable.
- Only normalized GeoJSON datasets are rendered. Non-spatial tabular data and datasets that do not normalize to geometry contribute no map features.
- Drill holes without longitude and latitude are excluded from the map and spatial coordinate analysis.
- Spatial-layer visibility is controlled locally for the map; it does not persist changes back to the backend layer `visible` flag.
- Mining area digitizing/editing and spatial layer CRUD remain outside this stage; the existing project workspace permits area creation by GeoJSON input, and Stage 9 already supports persisted area CRUD.
