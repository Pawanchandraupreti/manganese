# Deterministic Analytical Tools

Stage 2 adds reusable analytical functions under `backend/app/geospatial/`, `backend/app/reserves/`, and `backend/app/production/`. The functions do not call an LLM. Stage 3 agents invoke them through a central registry that exposes stable names, descriptions, Pydantic input and output schemas, execution status, duration, result, and calculation provenance. Registry entry points are `get_tool(name)` and `list_tools()` in `backend/app/analytical_tools/registry.py`.

Each completed result labels itself as a calculated result and records the actual inputs, method, formulas, units, and assumptions. Invalid schemas and domain errors produce a failed execution result. Non-finite numerical values are rejected. The tools and agents are not yet mounted as domain HTTP endpoints.

## Geospatial calculations

GeoJSON used by area and point-in-polygon operations is interpreted as WGS84 longitude/latitude (x/y) coordinates. The tools validate finite coordinate values and ranges, empty/invalid geometry, polygon topology, and unsplit antimeridian-crossing geometry. They report issues; they do not silently repair geometries.

- **Area:** transform a Polygon or MultiPolygon into a local Lambert azimuthal equal-area CRS (metres), then use its planar area. `area_km2 = area_m2 / 1,000,000`. The response includes a WGS84 bounding box and the local projected CRS.
- **Distance and point spacing:** transform locations into a local azimuthal-equidistant CRS and calculate Euclidean distances in metres. Drill-hole spacing reports nearest-neighbour minimum, mean, and maximum; a single hole has no nearest-neighbour statistic.
- **Point-in-polygon:** use polygon `covers(point)`, so a point on the boundary counts as contained.
- **Clustering:** deterministic DBSCAN over projected metric coordinates. `radius_m` is the neighbourhood radius, and `minimum_points` counts the point itself. Labels follow input order; `-1` means noise.
- **Coordinate transformation and layer processing:** use source and target CRSs supplied alongside the GeoJSON, preserve feature IDs/properties, and return feature counts, geometry-type counts, and transformed bounds. The transformer uses traditional GIS x/y axis order; see the [pyproj Transformer documentation](https://pyproj4.github.io/pyproj/stable/api/transformer.html).
- **Quality checks:** validate GeoJSON geometry structure/topology and coordinate ranges, and report invalid coordinate row indices without dropping input rows.

Planar area uses an equal-area projection centered on an interior point. Distance calculations are intended for local mine-scale data. This stage rejects antimeridian-crossing geometries/point sets rather than choosing an ambiguous planar representation. Reprojection uses pyproj and geometry operations use Shapely; see the [Shapely manual](https://shapely.readthedocs.io/en/stable/manual.html).

## Resource and grade calculations

All input field names encode the expected units. Grade and recovery inputs are percentages from 0 through 100; density is dry tonnes per cubic metre; area is square metres; thickness and sample depths are metres. The tools do not infer or convert units.

```text
volume_m3               = area_m2 × thickness_m
ore_tonnes              = volume_m3 × density_t_per_m3
contained_mn_tonnes     = ore_tonnes × grade_mn_percent / 100
recoverable_mn_tonnes   = contained_mn_tonnes × recovery_percent / 100
```

Sample statistics include mean, median, population standard deviation, min/max, and a separate missing count. Missing assays are excluded. The weighted mean uses interval length as its weight:

```text
weighted_grade_percent = Σ(grade_percent × interval_length_m) / Σ(interval_length_m)
```

Drill-hole summaries report sample counts and mean/weighted Mn grades by supplied hole ID. Resource scenarios require caller-supplied `low`, `base`, and `high` inputs. Sensitivity varies area, thickness, density, grade, and recovery one at a time by the selected percentage; grade and recovery percentages are clipped to 0–100. These are deterministic scenario calculations. They do not estimate probability, geological continuity, economic viability, or a code-compliant mineral resource/reserve.

## Production calculations

Availability, utilization, grade, and recovery are entered as percentages from 0 through 100. Capacity and inventory must both use ore tonnes.

```text
effective_capacity_t_per_year = nominal_capacity × availability/100 × utilization/100
mine_life_years               = ore_resource_tonnes / effective_capacity_t_per_year
annual_mined_tonnes           = min(resource_remaining, effective_capacity × ramp_factor)
annual_recovered_mn_tonnes    = annual_mined_tonnes × grade/100 × recovery/100
```

The mine-life output includes the fractional theoretical result and the ceiling in whole operating years. The annual schedule applies the supplied ramp percentages to the corresponding initial years, then uses 100% capacity. It never mines more than the remaining modeled inventory and reports depletion explicitly. Bottleneck analysis selects the lowest of supplied comparable capacities. Scenario comparison includes steady-state recovered Mn; it does not model ramp-up.

Production tools do not model dilution, mining loss, cutoff grade, costs, equipment calendars, permitting, logistics beyond a caller-supplied bottleneck capacity, or financial returns. Sensitivity is one variable at a time, not a probability distribution. A `None` sensitivity mine-life value indicates zero effective throughput.

## Tool inventory

Use `list_tools()` to inspect the live input/output schemas. Current registered names are:

- `geospatial.coordinate_quality`, `geospatial.geojson_quality`, `geospatial.polygon_area`, `geospatial.distance`, `geospatial.point_in_polygon`, `geospatial.transform_geojson`, `geospatial.drill_hole_distribution`, `geospatial.spatial_clustering`
- `reserve.resource_estimate`, `reserve.grade_statistics`, `reserve.weighted_grade`, `reserve.drill_hole_summary`, `reserve.resource_scenarios`, `reserve.sensitivity`
- `production.throughput`, `production.mine_life`, `production.schedule`, `production.bottleneck`, `production.compare_scenarios`, `production.sensitivity`

Run the backend suite from `backend/` with `python -m pytest -q` (covers Stages 1–4).
