from math import isclose

import pytest
from pydantic import BaseModel, Field, ValidationError

from app.analytical_tools.base import AnalyticalTool, ToolOutcome, ToolProvenance
from app.analytical_tools.registry import TOOL_REGISTRY, get_tool, list_tools
from app.geospatial.tools import (
    Coordinate, PolygonAreaInput, coordinate_quality, distance_m, drill_hole_distribution,
    geojson_quality, point_in_polygon, polygon_area, spatial_clusters, transform_geojson,
)
from app.production.tools import (
    BottleneckInput, MineLifeInput, ProductionSensitivityInput, ScheduleInput, ThroughputInput,
    bottleneck, calculate_mine_life, calculate_throughput, compare_scenarios,
    production_sensitivity, schedule_production,
)
from app.reserves.tools import (
    DrillHoleSamples, ResourceInput, SampleInterval, grade_statistics, resource_sensitivity,
    resource_scenarios, summarize_drill_holes, weighted_average_grade,
)


SQUARE_DEGREE = {
    "type": "Polygon",
    "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]],
}


def test_coordinate_and_geojson_quality_checks():
    quality = coordinate_quality([
        {"longitude": 77.2, "latitude": 28.6},
        {"longitude": 190, "latitude": 10},
        None,
    ])
    assert quality.total_count == 3
    assert quality.valid_count == 1
    assert [issue["index"] for issue in quality.issues] == [1, 2]
    assert geojson_quality(SQUARE_DEGREE).valid
    non_finite = geojson_quality({"type": "Point", "coordinates": [float("nan"), 1]})
    assert not non_finite.valid
    assert "finite" in non_finite.issues[0].lower() or "invalid" in non_finite.issues[0].lower()
    bow_tie = {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [0, 1], [1, 0], [0, 0]]]}
    invalid = geojson_quality(bow_tie)
    assert not invalid.valid
    assert "topology" in invalid.issues[0].lower()


def test_polygon_area_uses_metric_equal_area_projection():
    result = polygon_area(SQUARE_DEGREE)
    assert 12_000_000_000 < result.area_m2 < 13_000_000_000
    assert isclose(result.area_km2, result.area_m2 / 1_000_000)
    assert result.bbox_wgs84 == [0.0, 0.0, 1.0, 1.0]
    assert "+proj=laea" in result.projected_crs


def test_polygon_area_accepts_polygon_feature_collection():
    collection = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": SQUARE_DEGREE},
        {"type": "Feature", "properties": {}, "geometry": SQUARE_DEGREE},
    ]}
    result = polygon_area(collection)
    assert result.area_m2 == pytest.approx(polygon_area(SQUARE_DEGREE).area_m2)


def test_invalid_geometry_wrong_type_and_antimeridian_are_rejected():
    bow_tie = {"type": "Polygon", "coordinates": [[[0, 0], [1, 1], [0, 1], [1, 0], [0, 0]]]}
    with pytest.raises(ValueError, match="topology"):
        polygon_area(bow_tie)
    with pytest.raises(ValueError, match="Polygon"):
        polygon_area({"type": "Point", "coordinates": [0, 0]})
    crosses_dateline = {"type": "Polygon", "coordinates": [[[179, 0], [-179, 0], [-179, 1], [179, 1], [179, 0]]]}
    with pytest.raises(ValueError, match="antimeridian"):
        polygon_area(crosses_dateline)
    with pytest.raises(ValidationError):
        Coordinate(longitude=0, latitude=91)


def test_metric_distance_and_point_in_polygon_boundary_semantics():
    distance, crs = distance_m(Coordinate(longitude=0, latitude=0), Coordinate(longitude=1, latitude=0))
    assert 111_000 < distance < 112_000
    assert "+proj=aeqd" in crs
    assert point_in_polygon(Coordinate(longitude=0.5, latitude=0.5), SQUARE_DEGREE)
    assert point_in_polygon(Coordinate(longitude=0, latitude=0.5), SQUARE_DEGREE)
    assert not point_in_polygon(Coordinate(longitude=2, latitude=2), SQUARE_DEGREE)


def test_geojson_coordinate_transform_respects_xy_order_and_preserves_features():
    feature_collection = {
        "type": "FeatureCollection",
        "features": [{"type": "Feature", "id": "p1", "properties": {"hole": "DH-1"},
                      "geometry": {"type": "Point", "coordinates": [15, 60]}}],
    }
    result = transform_geojson(feature_collection, "EPSG:4326", "EPSG:32633")
    transformed = result.geojson["features"][0]
    assert transformed["id"] == "p1"
    assert transformed["properties"]["hole"] == "DH-1"
    easting, northing = transformed["geometry"]["coordinates"]
    assert 499_000 < easting < 501_000
    assert 6_650_000 < northing < 6_660_000
    assert result.feature_count == 1
    assert result.geometry_types == {"Point": 1}
    with pytest.raises(ValueError, match="reference system"):
        transform_geojson(feature_collection, "not-a-crs", "EPSG:4326")


def test_drill_hole_spacing_and_dbscan_clusters_are_deterministic():
    coordinates = [Coordinate(longitude=x, latitude=0) for x in (0, 0.001, 0.002, 0.1)]
    distribution = drill_hole_distribution(coordinates)
    assert distribution.hole_count == 4
    assert distribution.minimum_nearest_neighbor_m < 120
    assert distribution.maximum_nearest_neighbor_m > 10_000
    clusters = spatial_clusters(coordinates, radius_m=150, minimum_points=2)
    assert clusters.labels == [1, 1, 1, -1]
    assert clusters.cluster_count == 1
    assert clusters.noise_count == 1
    with pytest.raises(ValueError, match="At least one"):
        drill_hole_distribution([])


def test_resource_equations_grade_statistics_and_weighted_grade():
    value = ResourceInput(area_m2=1000, thickness_m=10, density_t_per_m3=2.5,
                          grade_mn_percent=30, recovery_percent=80)
    estimate = get_tool("reserve.resource_estimate").execute(value.model_dump())
    assert estimate.status == "completed"
    assert estimate.output["estimate"]["volume_m3"] == 10_000
    assert estimate.output["estimate"]["ore_tonnes"] == 25_000
    assert estimate.output["estimate"]["contained_mn_tonnes"] == 7_500
    assert estimate.output["estimate"]["recoverable_mn_tonnes"] == 6_000
    assert estimate.provenance.result_kind == "calculated"
    assert estimate.provenance.inputs["area_m2"] == 1000
    assert "not a code-compliant" in estimate.provenance.assumptions[-1]
    invalid_units = get_tool("reserve.resource_estimate").execute({
        "area_m2": 1000, "thickness_m": "10 feet", "density_t_per_m3": 2.5,
        "grade_mn_percent": 30, "recovery_percent": 80,
    })
    assert invalid_units.status == "failed"
    assert "validation failed" in invalid_units.error.lower()

    stats = grade_statistics([30, None, 40, 50])
    assert stats.sample_count == 3 and stats.missing_count == 1
    assert stats.mean_percent == 40 and stats.median_percent == 40
    assert isclose(stats.population_std_dev_percentage_points, 8.1649658093, rel_tol=1e-8)
    weighted = weighted_average_grade([
        SampleInterval(depth_from_m=0, depth_to_m=1, grade_mn_percent=10),
        SampleInterval(depth_from_m=1, depth_to_m=4, grade_mn_percent=40),
        SampleInterval(depth_from_m=4, depth_to_m=5, grade_mn_percent=None),
    ])
    assert weighted.weighted_average_grade_mn_percent == 32.5
    assert weighted.included_intervals == 2
    assert weighted.excluded_missing_grade_intervals == 1


def test_reserve_edge_cases_scenarios_sensitivity_and_hole_summary():
    with pytest.raises(ValidationError):
        ResourceInput(area_m2=-1, thickness_m=1, density_t_per_m3=2,
                      grade_mn_percent=30, recovery_percent=80)
    with pytest.raises(ValidationError):
        ResourceInput(area_m2=1, thickness_m=1, density_t_per_m3=2,
                      grade_mn_percent=101, recovery_percent=80)
    with pytest.raises(ValidationError):
        ResourceInput(area_m2=float("nan"), thickness_m=1, density_t_per_m3=2,
                      grade_mn_percent=30, recovery_percent=80)
    with pytest.raises(ValueError, match="non-missing"):
        grade_statistics([None])
    with pytest.raises(ValueError, match="0 and 100"):
        grade_statistics([130])
    with pytest.raises(ValueError, match="depth_to_m"):
        weighted_average_grade([SampleInterval(depth_from_m=2, depth_to_m=1, grade_mn_percent=10)])

    base = ResourceInput(area_m2=1000, thickness_m=10, density_t_per_m3=2.5,
                         grade_mn_percent=30, recovery_percent=80)
    scenarios = resource_scenarios({"low": base, "base": base, "high": base})
    assert scenarios.estimates["base"].ore_tonnes == 25_000
    with pytest.raises(ValueError, match="low, base, and high"):
        resource_scenarios({"base": base})
    sensitivity = resource_sensitivity(base, 10)
    assert sensitivity.sensitivities["thickness_m"]["low"].ore_tonnes == 22_500
    assert sensitivity.sensitivities["grade_mn_percent"]["high"].contained_mn_tonnes == 8_250

    summary = summarize_drill_holes([
        DrillHoleSamples(hole_id="DH-1", intervals=[
            SampleInterval(depth_from_m=0, depth_to_m=1, grade_mn_percent=20),
            SampleInterval(depth_from_m=1, depth_to_m=3, grade_mn_percent=40),
        ]),
        DrillHoleSamples(hole_id="DH-2", intervals=[]),
    ])
    assert summary.hole_count == 2
    assert summary.holes[0].mean_grade_mn_percent == 30
    assert summary.holes[0].weighted_grade_mn_percent == pytest.approx(33.3333333333)
    assert summary.holes[1].mean_grade_mn_percent is None


def test_production_throughput_mine_life_and_schedule_depletion():
    throughput = calculate_throughput(ThroughputInput(nominal_capacity_t_per_year=1000,
                                                      availability_percent=90, utilization_percent=80))
    assert throughput.effective_capacity_t_per_year == 720
    mine_life = calculate_mine_life(MineLifeInput(ore_resource_tonnes=5000,
                                                  nominal_capacity_t_per_year=1000,
                                                  availability_percent=90, utilization_percent=80))
    assert mine_life.whole_operating_years == 7
    with pytest.raises(ValueError, match="zero"):
        calculate_mine_life(MineLifeInput(ore_resource_tonnes=100, nominal_capacity_t_per_year=1000,
                                          availability_percent=0, utilization_percent=80))

    schedule = schedule_production(ScheduleInput(ore_resource_tonnes=500,
        nominal_capacity_t_per_year=200, availability_percent=100, utilization_percent=80,
        ore_grade_mn_percent=40, recovery_percent=90, ramp_up_percent_by_year=[50, 100]))
    assert [year.ore_mined_tonnes for year in schedule.schedule] == [80, 160, 160, 100]
    assert [year.resource_remaining_tonnes for year in schedule.schedule] == [420, 260, 100, 0]
    assert schedule.total_ore_mined_tonnes == 500
    assert schedule.total_manganese_recovered_tonnes == 180
    assert schedule.depleted
    with pytest.raises(ValueError, match="Ramp-up"):
        schedule_production(ScheduleInput(ore_resource_tonnes=10, nominal_capacity_t_per_year=10,
            availability_percent=100, utilization_percent=100, ore_grade_mn_percent=30,
            recovery_percent=80, ramp_up_percent_by_year=[0]))
    with pytest.raises(ValueError, match="maximum_years"):
        schedule_production(ScheduleInput(ore_resource_tonnes=100, nominal_capacity_t_per_year=10,
            availability_percent=100, utilization_percent=100, ore_grade_mn_percent=30,
            recovery_percent=80, maximum_years=2))


def test_production_bottleneck_scenarios_and_sensitivity():
    result = bottleneck({"mine": 1000, "plant": 700, "rail": 800})
    assert result.bottleneck == "plant"
    assert result.limiting_capacity_t_per_year == 700
    with pytest.raises(ValueError, match="positive"):
        bottleneck({"plant": 0})
    comparison = compare_scenarios([{
        "name": "base", "ore_resource_tonnes": 1_000_000, "nominal_capacity_t_per_year": 200_000,
        "availability_percent": 90, "utilization_percent": 80, "ore_grade_mn_percent": 35,
        "recovery_percent": 85,
    }])
    assert comparison.scenarios[0].effective_capacity_t_per_year == 144_000
    assert comparison.scenarios[0].whole_operating_years == 7
    sensitivity = production_sensitivity(ProductionSensitivityInput(
        ore_resource_tonnes=1000, nominal_capacity_t_per_year=100,
        availability_percent=90, utilization_percent=80, variation_percent=100))
    assert sensitivity.sensitivity_by_parameter["availability_percent"]["low"] is None
    with pytest.raises(ValueError, match="unique"):
        compare_scenarios([
            {"name": "same", "ore_resource_tonnes": 100, "nominal_capacity_t_per_year": 100,
             "availability_percent": 100, "utilization_percent": 100,
             "ore_grade_mn_percent": 20, "recovery_percent": 80},
            {"name": "same", "ore_resource_tonnes": 200, "nominal_capacity_t_per_year": 100,
             "availability_percent": 100, "utilization_percent": 100,
             "ore_grade_mn_percent": 20, "recovery_percent": 80},
        ])


def test_tool_framework_validates_times_and_preserves_provenance():
    class Input(BaseModel):
        count: int = Field(gt=0)

    class Output(BaseModel):
        doubled: int

    tool = AnalyticalTool(
        name="test.double", description="Double an integer", input_schema=Input, output_schema=Output,
        handler=lambda value: ToolOutcome(output=Output(doubled=value.count * 2),
            provenance=ToolProvenance(method="exact integer multiplication", formulas=["output = input * 2"],
                                      inputs=value.model_dump())),
    )
    execution = tool.execute({"count": 3})
    assert execution.status == "completed"
    assert execution.output == {"doubled": 6}
    assert execution.duration_ms >= 0
    assert execution.provenance.inputs == {"count": 3}
    failed = tool.execute({"count": 0})
    assert failed.status == "failed"
    assert failed.error
    assert failed.output is None
    assert len(TOOL_REGISTRY) >= 19
    assert get_tool("geospatial.polygon_area").input_schema is PolygonAreaInput
    assert list_tools()[0]["input_schema"]["title"] == "CoordinateQualityInput"
