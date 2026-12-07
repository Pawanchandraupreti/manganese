import { useEffect, useMemo, useRef, useState } from "react";
import type { Feature, FeatureCollection, Geometry, Position } from "geojson";
import * as maplibregl from "maplibre-gl";
import type { ErrorEvent, MapMouseEvent } from "maplibre-gl";
import { useMutation, useQueries, useQuery } from "@tanstack/react-query";
import { Activity, AlertTriangle, Crosshair, Layers3, Map as MapIcon, MapPinned, RefreshCw, RotateCcw, Search, SlidersHorizontal } from "lucide-react";
import { toast } from "sonner";
import { api } from "../api/client";
import type { Dataset, DrillHole, MiningArea, SpatialLayer } from "../api/types";

type Props = { projectId: string };
type FeatureProps = Record<string, unknown>;
type MapFeature = Feature<Geometry, FeatureProps>;
type MapCollection = FeatureCollection<Geometry, FeatureProps>;
const MAP_STYLE = import.meta.env.VITE_MAP_STYLE_URL || "https://tiles.openfreemap.org/styles/liberty";
const emptyCollection = (): MapCollection => ({ type: "FeatureCollection", features: [] });

function isRecord(value: unknown): value is Record<string, unknown> { return Boolean(value) && typeof value === "object" && !Array.isArray(value); }
function isGeometry(value: unknown): value is Geometry { return isRecord(value) && typeof value.type === "string" && ("coordinates" in value || (value.type === "GeometryCollection" && Array.isArray(value.geometries))); }
function asFeatures(value: unknown, properties: FeatureProps = {}): MapFeature[] {
  if (!isRecord(value)) return [];
  if ("geojson" in value) return asFeatures(value.geojson, properties);
  const kind = value.type;
  if (kind === "FeatureCollection" && Array.isArray(value.features)) {
    return value.features.filter((item): item is Record<string, unknown> => isRecord(item)).flatMap((item) => isGeometry(item.geometry) ? [{ type: "Feature", geometry: item.geometry, properties: { ...(isRecord(item.properties) ? item.properties : {}), ...properties } } as MapFeature] : []);
  }
  if (kind === "Feature") return isGeometry(value.geometry) ? [{ type: "Feature", geometry: value.geometry, properties: { ...(isRecord(value.properties) ? value.properties : {}), ...properties } } as MapFeature] : [];
  return isGeometry(value) ? [{ type: "Feature", geometry: value, properties } as MapFeature] : [];
}
function decorate(features: MapFeature[], extra: FeatureProps): MapFeature[] { return features.map((feature) => ({ ...feature, properties: { ...(feature.properties || {}), ...extra } })); }
function escapeHtml(value: unknown): string { return String(value ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]!); }
function lineCoords(feature: MapFeature): Position[] {
  const coords: Position[] = [];
  const visit = (value: unknown) => { if (Array.isArray(value) && typeof value[0] === "number" && typeof value[1] === "number") coords.push(value as Position); else if (Array.isArray(value)) value.forEach(visit); };
  if (feature.geometry.type !== "GeometryCollection") visit(feature.geometry.coordinates);
  else feature.geometry.geometries.forEach((g) => visit("coordinates" in g ? g.coordinates : []));
  return coords;
}

export function GeospatialExplorer({ projectId }: Props) {
  const areas = useQuery({ queryKey: ["project", projectId, "areas"], queryFn: () => api.miningAreas(projectId) });
  const layers = useQuery({ queryKey: ["project", projectId, "spatial-layers"], queryFn: () => api.spatialLayers(projectId) });
  const holes = useQuery({ queryKey: ["project", projectId, "drill-holes"], queryFn: () => api.drillHoles(projectId) });
  const datasets = useQuery({ queryKey: ["project", projectId, "datasets"], queryFn: () => api.datasets(projectId) });
  const readyDatasets = datasets.data?.filter((d) => d.status === "ready") ?? [];
  const [selectedDatasetIds, setSelectedDatasetIds] = useState<string[]>([]);
  const [selectedLayerIds, setSelectedLayerIds] = useState<string[]>([]);
  const [showAreas, setShowAreas] = useState(true);
  const [showDrillHoles, setShowDrillHoles] = useState(true);
  const [showDatasets, setShowDatasets] = useState(true);
  const [activeAreaId, setActiveAreaId] = useState("");
  const [clusterRadius, setClusterRadius] = useState("500");
  const [selectedFeature, setSelectedFeature] = useState<{ title: string; properties: FeatureProps } | null>(null);
  const [coords, setCoords] = useState<[number, number] | null>(null);
  const [mapLoaded, setMapLoaded] = useState(false);
  const [mapError, setMapError] = useState("");
  const [mapRetry, setMapRetry] = useState(0);
  const [layerSelectionReady, setLayerSelectionReady] = useState(false);
  const selectedDatasets = readyDatasets.filter((dataset) => selectedDatasetIds.includes(dataset.id));
  const normalized = useQueries({ queries: selectedDatasets.map((d) => ({ queryKey: ["dataset", d.id, "normalized"], queryFn: () => api.normalizedDataset(d.id), staleTime: 60_000 })) });
  const mapFeatures = useMemo(() => {
    const areaFeatures = showAreas ? (areas.data ?? []).flatMap((area: MiningArea) => decorate(asFeatures(area.boundary_geojson, { name: area.name, area_sq_km: area.area_sq_km }), { __kind: "mining-area", __id: area.id })) : [];
    const layerFeatures = (layers.data ?? []).filter((layer: SpatialLayer) => selectedLayerIds.includes(layer.id)).flatMap((layer: SpatialLayer) => decorate(asFeatures(layer.geojson, { name: layer.name, layer_type: layer.layer_type }), { __kind: "spatial-layer", __id: layer.id }));
    const datasetFeatures = showDatasets ? selectedDatasets.flatMap((dataset: Dataset, index) => decorate(asFeatures(normalized[index]?.data), { __kind: "dataset", __id: dataset.id, __name: dataset.name })) : [];
    const holeFeatures: MapFeature[] = showDrillHoles ? (holes.data ?? []).filter((hole: DrillHole) => hole.collar_longitude != null && hole.collar_latitude != null).map((hole: DrillHole) => ({ type: "Feature", geometry: { type: "Point", coordinates: [hole.collar_longitude!, hole.collar_latitude!] }, properties: { __kind: "drill-hole", __id: hole.id, name: hole.name, total_depth_m: hole.total_depth_m, sample_count: hole.sample_count } })) : [];
    return { areas: { type: "FeatureCollection", features: areaFeatures } as MapCollection, layers: { type: "FeatureCollection", features: layerFeatures } as MapCollection, datasets: { type: "FeatureCollection", features: datasetFeatures } as MapCollection, holes: { type: "FeatureCollection", features: holeFeatures } as MapCollection };
  }, [areas.data, layers.data, holes.data, selectedDatasets, normalized, showAreas, showDatasets, showDrillHoles, selectedLayerIds]);
  const allFeatures = useMemo(() => [...mapFeatures.areas.features, ...mapFeatures.layers.features, ...mapFeatures.datasets.features, ...mapFeatures.holes.features], [mapFeatures]);
  const analysisInput = useMemo(() => {
    const activeArea = (areas.data ?? []).find((area) => area.id === activeAreaId) ?? (areas.data?.length === 1 ? areas.data[0] : undefined);
    const boundary = activeArea?.boundary_geojson;
    const points = (holes.data ?? []).filter((hole) => hole.collar_longitude != null && hole.collar_latitude != null).map((hole) => ({ longitude: hole.collar_longitude!, latitude: hole.collar_latitude! }));
    return { boundary, points, areaName: activeArea?.name };
  }, [areas.data, holes.data, activeAreaId]);
  const analysis = useMutation({ mutationFn: () => {
    if (!analysisInput.boundary && analysisInput.points.length === 0) throw new Error("Add a mining boundary or drill-hole coordinates before running spatial analysis.");
    const radius = Number(clusterRadius);
    return api.geospatialAnalysis(projectId, { request: "Evaluate the selected project boundary and drill-hole spatial distribution using the supplied persisted data.", ...(analysisInput.boundary ? { boundary_geojson: analysisInput.boundary } : {}), ...(analysisInput.points.length ? { drill_hole_coordinates: analysisInput.points } : {}), ...(Number.isFinite(radius) && radius > 0 ? { cluster_radius_m: radius } : {}) });
  }, onSuccess: () => toast.success("Spatial analysis completed"), onError: (error) => toast.error(error.message) });

  useEffect(() => {
    if (!layers.isSuccess) return;
    if (!layerSelectionReady) { setSelectedLayerIds(layers.data.filter((layer) => layer.visible).map((layer) => layer.id)); setLayerSelectionReady(true); }
    else setSelectedLayerIds((previous) => previous.filter((id) => layers.data.some((layer) => layer.id === id)));
  }, [layers.data, layers.isSuccess, layerSelectionReady]);

  const [mapHost, setMapHost] = useState<HTMLDivElement | null>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const popupRef = useRef<maplibregl.Popup | null>(null);
  const initialFitDone = useRef(false);
  useEffect(() => {
    if (!mapHost || mapRef.current) return;
    setMapError("");
    const map = new maplibregl.Map({ container: mapHost, style: MAP_STYLE, center: [0, 0], zoom: 2, attributionControl: false, cooperativeGestures: true });
    map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), "top-right");
    map.addControl(new maplibregl.ScaleControl({ maxWidth: 130, unit: "metric" }), "bottom-left");
    map.addControl(new maplibregl.AttributionControl({ compact: true }), "bottom-right");
    map.on("load", () => {
      setMapLoaded(true); setMapError("");
      map.addSource("manganese-areas", { type: "geojson", data: emptyCollection() });
      map.addSource("manganese-layers", { type: "geojson", data: emptyCollection() });
      map.addSource("manganese-datasets", { type: "geojson", data: emptyCollection() });
      map.addSource("manganese-drill-holes", { type: "geojson", data: emptyCollection() });
      map.addLayer({ id: "area-fill", type: "fill", source: "manganese-areas", paint: { "fill-color": "#3c9671", "fill-opacity": 0.13 } });
      map.addLayer({ id: "area-line", type: "line", source: "manganese-areas", paint: { "line-color": "#247651", "line-width": 2.2 } });
      map.addLayer({ id: "spatial-fill", type: "fill", source: "manganese-layers", paint: { "fill-color": "#54a8b9", "fill-opacity": 0.20 } });
      map.addLayer({ id: "spatial-line", type: "line", source: "manganese-layers", paint: { "line-color": "#288599", "line-width": 2 } });
      map.addLayer({ id: "spatial-points", type: "circle", source: "manganese-layers", paint: { "circle-radius": 5, "circle-color": "#288599", "circle-stroke-width": 1.5, "circle-stroke-color": "#ffffff" } });
      map.addLayer({ id: "dataset-fill", type: "fill", source: "manganese-datasets", paint: { "fill-color": "#d39d49", "fill-opacity": 0.16 } });
      map.addLayer({ id: "dataset-line", type: "line", source: "manganese-datasets", paint: { "line-color": "#be8129", "line-width": 1.8 } });
      map.addLayer({ id: "dataset-points", type: "circle", source: "manganese-datasets", paint: { "circle-radius": 4.5, "circle-color": "#c48830", "circle-stroke-width": 1.5, "circle-stroke-color": "#fff" } });
      map.addLayer({ id: "drill-hole-points", type: "circle", source: "manganese-drill-holes", paint: { "circle-radius": ["interpolate", ["linear"], ["zoom"], 3, 4, 11, 8], "circle-color": "#bd574d", "circle-stroke-color": "#fff", "circle-stroke-width": 1.8 } });
      map.on("click", (event: MapMouseEvent) => {
        const visibleLayers = ["area-fill", "area-line", "spatial-fill", "spatial-line", "spatial-points", "dataset-fill", "dataset-line", "dataset-points", "drill-hole-points"].filter((id) => map.getLayer(id));
        const feature = map.queryRenderedFeatures(event.point, { layers: visibleLayers })[0];
        if (!feature) { popupRef.current?.remove(); setSelectedFeature(null); return; }
        const props = (feature.properties ?? {}) as FeatureProps;
        const kind = String(props.__kind ?? "Map feature");
        const label = String(props.name ?? props.__name ?? props.id ?? kind);
        setSelectedFeature({ title: label, properties: props });
        const card = document.createElement("div");
        card.innerHTML = `<strong>${escapeHtml(label)}</strong><small>${escapeHtml(kind.replaceAll("-", " "))}</small>`;
        popupRef.current?.remove();
        popupRef.current = new maplibregl.Popup({ closeButton: true, closeOnClick: false, maxWidth: "260px" }).setLngLat(event.lngLat).setDOMContent(card).addTo(map);
      });
      let lastCoordAt = 0;
      map.on("mousemove", (event: MapMouseEvent) => { const now = Date.now(); if (now - lastCoordAt < 110) return; lastCoordAt = now; setCoords([event.lngLat.lng, event.lngLat.lat]); });
      mapRef.current = map;
    });
    map.on("error", (event: ErrorEvent) => { if (!map.isStyleLoaded()) setMapError(event.error?.message || "The map style could not be loaded."); });
    return () => { popupRef.current?.remove(); popupRef.current = null; mapRef.current = null; map.remove(); setMapLoaded(false); };
  }, [mapHost, mapRetry]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapLoaded) return;
    for (const [key, sourceId] of [["areas", "manganese-areas"], ["layers", "manganese-layers"], ["datasets", "manganese-datasets"], ["holes", "manganese-drill-holes"]] as const) {
      const source = map.getSource(sourceId) as maplibregl.GeoJSONSource | undefined;
      source?.setData(mapFeatures[key]);
    }
  }, [mapFeatures, mapLoaded]);

  const haveBaseData = areas.isError || layers.isError || holes.isError || datasets.isError;
  const loading = areas.isLoading || layers.isLoading || holes.isLoading || datasets.isLoading;
  function fitProject() {
    const map = mapRef.current;
    if (!map || !allFeatures.length) return;
    const coords = allFeatures.flatMap(lineCoords);
    if (!coords.length) return;
    const bounds = coords.reduce((result, point) => result.extend([point[0], point[1]]), new maplibregl.LngLatBounds([coords[0][0], coords[0][1]], [coords[0][0], coords[0][1]]));
    if (bounds.getNorth() - bounds.getSouth() < 0.001 && bounds.getEast() - bounds.getWest() < 0.001) {
      map.flyTo({ center: bounds.getCenter(), zoom: 13 });
    } else map.fitBounds(bounds, { padding: 56, maxZoom: 13, duration: 500 });
  }
  useEffect(() => { initialFitDone.current = false; }, [projectId]);
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapLoaded || initialFitDone.current || !allFeatures.length) return;
    const points = allFeatures.flatMap(lineCoords);
    if (!points.length) return;
    const first = points[0];
    const bounds = points.slice(1).reduce((result, point) => result.extend([point[0], point[1]]), new maplibregl.LngLatBounds([first[0], first[1]], [first[0], first[1]]));
    if (bounds.getNorth() - bounds.getSouth() < 0.001 && bounds.getEast() - bounds.getWest() < 0.001) map.flyTo({ center: bounds.getCenter(), zoom: 13, duration: 0 });
    else map.fitBounds(bounds, { padding: 56, maxZoom: 13, duration: 0 });
    initialFitDone.current = true;
  }, [allFeatures, mapLoaded]);
  function toggleDataset(id: string) { setSelectedDatasetIds((ids) => ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]); }
  function toggleLayer(id: string) { setSelectedLayerIds((ids) => ids.includes(id) ? ids.filter((x) => x !== id) : [...ids, id]); }
  async function refreshOverlays() { await Promise.all([areas.refetch(), layers.refetch(), holes.refetch(), datasets.refetch(), ...normalized.map((query) => query.refetch())]); toast.success("Project overlays refreshed"); }
  const analysisEnvelope = analysis.data;
  const analysisResponse = isRecord(analysisEnvelope?.output) ? analysisEnvelope.output : analysisEnvelope;
  const analysisRows = isRecord(analysisResponse?.analyses) ? Object.entries(analysisResponse.analyses) : [];
  const analysisFindings = Array.isArray(analysisResponse?.findings) ? analysisResponse.findings.filter(isRecord) : [];

  return <div className="geo-explorer">
    <div className="geo-toolbar"><div><span className="eyebrow">PROJECT MAP</span><h2>Geospatial explorer</h2></div><div className="geo-toolbar-actions"><span className="geo-record-count"><MapPinned size={14} /> {allFeatures.length} visible features</span><button className="button button-secondary" onClick={fitProject} disabled={!allFeatures.length}><Crosshair size={15} /> Fit project</button><button className="button button-secondary" onClick={() => mapRef.current?.flyTo({ center: [0, 0], zoom: 2, duration: 500 })}><RotateCcw size={15} /> Reset view</button><button className="button button-secondary" onClick={() => void refreshOverlays()} disabled={loading}><RefreshCw size={15} /> Refresh overlays</button></div></div>
    <div className="geo-layout"><aside className="geo-sidepanel">
      <section className="geo-panel-section"><div className="geo-panel-title"><Layers3 size={15} /><strong>Map layers</strong></div>
        <label className="geo-toggle-row"><input type="checkbox" checked={showAreas} onChange={(e) => setShowAreas(e.target.checked)} /><span className="layer-swatch swatch-area" /><span className="geo-toggle-copy"><strong>Mining boundaries</strong><small>{areas.data?.length ?? 0} saved areas</small></span></label>
        <label className="geo-toggle-row"><input type="checkbox" checked={showDrillHoles} onChange={(e) => setShowDrillHoles(e.target.checked)} /><span className="layer-swatch swatch-hole" /><span className="geo-toggle-copy"><strong>Drill-hole collars</strong><small>{holes.data?.filter((hole) => hole.collar_latitude != null && hole.collar_longitude != null).length ?? 0} located holes</small></span></label>
        <label className="geo-toggle-row"><input type="checkbox" checked={showDatasets} onChange={(e) => setShowDatasets(e.target.checked)} /><span className="layer-swatch swatch-dataset" /><span className="geo-toggle-copy"><strong>Selected datasets</strong><small>{selectedDatasets.length} of {readyDatasets.length} ready</small></span></label>
      </section>
      <section className="geo-panel-section"><div className="geo-panel-title"><MapIcon size={15} /><strong>Spatial layers</strong></div>{layers.isLoading ? <span className="geo-small-muted">Loading layers…</span> : layers.isError ? <span className="geo-small-error">Spatial layers are unavailable.</span> : (layers.data ?? []).length === 0 ? <span className="geo-small-muted">No saved spatial layers.</span> : layers.data!.map((layer) => <label className="geo-toggle-row geo-toggle-nested" key={layer.id}><input type="checkbox" checked={selectedLayerIds.includes(layer.id)} onChange={() => toggleLayer(layer.id)} /><span className="layer-swatch swatch-spatial" /><span className="geo-toggle-copy"><strong>{layer.name}</strong><small>{layer.layer_type || "Spatial layer"}</small></span></label>)}</section>
      <section className="geo-panel-section"><div className="geo-panel-title"><DatabaseIcon /><strong>Processed datasets</strong></div>{datasets.isLoading ? <span className="geo-small-muted">Loading datasets…</span> : datasets.isError ? <span className="geo-small-error">Datasets are unavailable.</span> : readyDatasets.length === 0 ? <span className="geo-small-muted">No ready spatial datasets.</span> : readyDatasets.map((dataset) => <label className="geo-toggle-row geo-toggle-nested" key={dataset.id}><input type="checkbox" checked={selectedDatasetIds.includes(dataset.id)} onChange={() => toggleDataset(dataset.id)} /><span className="layer-swatch swatch-dataset" /><span className="geo-toggle-copy"><strong>{dataset.name}</strong><small>{dataset.type} · {fmtBytes(dataset.file_size)}</small></span></label>)}
        {(datasets.data ?? []).filter((d) => d.status === "processing").length > 0 && <span className="geo-small-muted">Processing datasets are not yet selectable.</span>}
      </section>
      {selectedDatasets.some((d) => normalized[selectedDatasets.indexOf(d)]?.isError) && <div className="geo-data-warning"><AlertTriangle size={14} /> A selected dataset has no readable normalized GeoJSON output.</div>}
      <section className="geo-panel-section geo-analysis-section"><div className="geo-panel-title"><SlidersHorizontal size={15} /><strong>Spatial analysis</strong></div><label className="geo-control-label">Boundary to analyze<select className="workspace-input" value={activeAreaId} onChange={(e) => setActiveAreaId(e.target.value)}><option value="">{areas.data?.length === 1 ? areas.data[0].name : "Choose a mining area"}</option>{(areas.data ?? []).map((area) => <option key={area.id} value={area.id}>{area.name}</option>)}</select></label><label className="geo-control-label">Cluster radius (m)<input className="workspace-input" type="number" min="1" max="100000" value={clusterRadius} onChange={(e) => setClusterRadius(e.target.value)} /></label><button className="button button-primary geo-analyze-button" onClick={() => analysis.mutate()} disabled={analysis.isPending}>{analysis.isPending ? <><span className="spinner spinner-small" /> Analyzing…</> : <><Search size={15} /> Analyze persisted data</>}</button><p className="geo-small-muted">Uses the selected boundary and persisted drill-hole coordinates. Calculations are deterministic.</p></section>
    </aside>
    <div className="geo-map-column"><div className="geo-map-wrap"><div key={mapRetry} ref={setMapHost} className="geo-map" aria-label="Interactive project map" />{!mapLoaded && !mapError && <div className="map-loading"><span className="spinner" /> Loading basemap…</div>}{mapError && <div className="map-failure"><AlertTriangle size={18} /><strong>Basemap unavailable</strong><p>{mapError} Verify network access or set <code>VITE_MAP_STYLE_URL</code>.</p><button className="button button-secondary" onClick={() => setMapRetry((attempt) => attempt + 1)}>Retry map</button></div>}{loading && <div className="map-data-status"><span className="spinner spinner-small" /> Loading project overlays</div>}{haveBaseData && <div className="map-data-warning"><AlertTriangle size={14} /> One or more project overlays could not load.</div>}{!loading && !allFeatures.length && <div className="map-empty"><MapPinned size={20} /><strong>No visible geometry yet</strong><span>Add a mining area, drill-hole coordinates, or a processed spatial dataset.</span></div>}</div>
      <div className="map-statusbar"><span><i className={mapLoaded ? "map-live-dot" : "map-live-dot map-live-off"} />{mapLoaded ? "Map ready" : "Connecting"}</span><span>{coords ? `${coords[0].toFixed(5)}°, ${coords[1].toFixed(5)}°` : "Move over the map to inspect coordinates"}</span><span>WGS 84</span></div>
      <div className="map-legend"><span className="eyebrow">VISIBLE DATA</span>{showAreas && <span><i className="layer-swatch swatch-area" />Mining boundaries</span>}{showDrillHoles && <span><i className="layer-swatch swatch-hole" />Drill holes</span>}{selectedLayerIds.length > 0 && <span><i className="layer-swatch swatch-spatial" />Spatial layers</span>}{showDatasets && selectedDatasets.length > 0 && <span><i className="layer-swatch swatch-dataset" />Selected datasets</span>}</div>
      {selectedFeature && <section className="map-selection"><div><span className="eyebrow">SELECTED FEATURE</span><strong>{selectedFeature.title}</strong></div><div className="map-feature-props">{Object.entries(selectedFeature.properties).filter(([key]) => !key.startsWith("__")).slice(0, 5).map(([key, value]) => <span key={key}><b>{key.replaceAll("_", " ")}</b> {String(value ?? "—")}</span>)}</div></section>}
      {analysis.isError && <div className="geo-result geo-result-error"><AlertTriangle size={16} /><span>{analysis.error.message}</span></div>}
      {analysis.isSuccess && <section className="geo-result"><div className="geo-result-head"><span><span className="eyebrow">ANALYSIS OUTPUT</span><strong>{String(analysisResponse?.summary ?? "Spatial analysis completed")}</strong></span><button className="text-button" onClick={() => analysis.reset()}>Dismiss</button></div>{analysisRows.length > 0 && <div className="analysis-result-grid">{analysisRows.map(([key, value]) => <div className="analysis-result-card" key={key}><span>{key.replaceAll("_", " ")}</span><pre>{JSON.stringify(value, null, 2)}</pre></div>)}</div>}{analysisFindings.map((finding, index) => <p className="geo-small-muted" key={`${String(finding.source_tool ?? "finding")}-${index}`}><strong>{String(finding.evidence_class ?? "finding")}:</strong> {String(finding.statement ?? "")}</p>)}{analysisRows.length === 0 && <p className="geo-small-muted">No calculated outputs were returned for the supplied boundary or coordinates.</p>}<small>Inputs: {analysisInput.areaName ? `mining area “${analysisInput.areaName}”` : "no boundary"}; {analysisInput.points.length} drill-hole collars. Interpretation is separate from calculated outputs.</small></section>}
    </div></div>
  </div>;
}

function DatabaseIcon() { return <Activity size={15} />; }
function fmtBytes(value: number | null) { if (value == null) return "size unknown"; return value < 1_048_576 ? `${(value / 1024).toFixed(0)} KB` : `${(value / 1_048_576).toFixed(1)} MB`; }
