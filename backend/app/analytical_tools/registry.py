"""Central registry of deterministic domain tools."""

from app.analytical_tools.base import AnalyticalTool
from app.geospatial.tools import (
    CoordinateQualityInput,
    CoordinateQualityOutput,
    DrillHoleDistributionInput,
    DrillHoleDistributionOutput,
    DistanceInput,
    DistanceOutput,
    GeoJSONQualityInput,
    GeoJSONQualityOutput,
    PointInPolygonInput,
    PointInPolygonOutput,
    PolygonAreaInput,
    PolygonAreaOutput,
    SpatialClusteringInput,
    SpatialClusteringOutput,
    TransformGeoJSONInput,
    TransformGeoJSONOutput,
    clustering_handler,
    coordinate_quality_handler,
    distance_handler,
    drill_hole_distribution_handler,
    geojson_quality_handler,
    point_in_polygon_handler,
    polygon_area_handler,
    transform_geojson_handler,
)
from app.production.tools import (
    BottleneckInput,
    BottleneckOutput,
    CompareScenariosInput,
    CompareScenariosOutput,
    MineLifeInput,
    MineLifeOutput,
    ProductionSensitivityInput,
    ProductionSensitivityOutput,
    ScheduleInput,
    ScheduleOutput,
    ThroughputInput,
    ThroughputOutput,
    bottleneck_handler,
    compare_handler,
    mine_life_handler,
    schedule_handler,
    sensitivity_handler as production_sensitivity_handler,
    throughput_handler,
)
from app.reserves.tools import (
    DrillHoleSummaryInput,
    DrillHoleSummaryOutput,
    GradeStatisticsInput,
    GradeStatisticsOutput,
    ResourceEstimateOutput,
    ResourceInput,
    ResourceScenariosInput,
    ResourceScenariosOutput,
    SensitivityInput,
    SensitivityOutput,
    WeightedGradeInput,
    WeightedGradeOutput,
    drill_hole_summary_handler,
    grade_statistics_handler,
    resource_handler,
    scenarios_handler,
    sensitivity_handler as resource_sensitivity_handler,
    weighted_grade_handler,
)


_TOOLS = [
    AnalyticalTool("geospatial.coordinate_quality", "Validate WGS84 coordinate ranges and report bad row indices.", CoordinateQualityInput, CoordinateQualityOutput, coordinate_quality_handler),
    AnalyticalTool("geospatial.geojson_quality", "Check GeoJSON structure, coordinate ranges, and geometry topology.", GeoJSONQualityInput, GeoJSONQualityOutput, geojson_quality_handler),
    AnalyticalTool("geospatial.polygon_area", "Calculate polygon area in square metres and square kilometres.", PolygonAreaInput, PolygonAreaOutput, polygon_area_handler),
    AnalyticalTool("geospatial.distance", "Calculate metric distance between two WGS84 points.", DistanceInput, DistanceOutput, distance_handler),
    AnalyticalTool("geospatial.point_in_polygon", "Test whether a WGS84 point is inside or on a polygon boundary.", PointInPolygonInput, PointInPolygonOutput, point_in_polygon_handler),
    AnalyticalTool("geospatial.transform_geojson", "Transform GeoJSON coordinates between explicitly supplied CRSs.", TransformGeoJSONInput, TransformGeoJSONOutput, transform_geojson_handler),
    AnalyticalTool("geospatial.drill_hole_distribution", "Summarize nearest-neighbour distances among drill-hole collars.", DrillHoleDistributionInput, DrillHoleDistributionOutput, drill_hole_distribution_handler),
    AnalyticalTool("geospatial.spatial_clustering", "Cluster points using deterministic DBSCAN in a metric projection.", SpatialClusteringInput, SpatialClusteringOutput, clustering_handler),
    AnalyticalTool("reserve.resource_estimate", "Calculate volume, ore tonnes, contained Mn, and recoverable Mn.", ResourceInput, ResourceEstimateOutput, resource_handler),
    AnalyticalTool("reserve.grade_statistics", "Calculate descriptive statistics for Mn grades in percent.", GradeStatisticsInput, GradeStatisticsOutput, grade_statistics_handler),
    AnalyticalTool("reserve.weighted_grade", "Calculate sample-length-weighted Mn grade.", WeightedGradeInput, WeightedGradeOutput, weighted_grade_handler),
    AnalyticalTool("reserve.drill_hole_summary", "Summarize sample count, mean grade, and weighted grade by hole.", DrillHoleSummaryInput, DrillHoleSummaryOutput, drill_hole_summary_handler),
    AnalyticalTool("reserve.resource_scenarios", "Calculate user-supplied low, base, and high resource scenarios.", ResourceScenariosInput, ResourceScenariosOutput, scenarios_handler),
    AnalyticalTool("reserve.sensitivity", "Vary one resource-estimate input at a time by a stated percentage.", SensitivityInput, SensitivityOutput, resource_sensitivity_handler),
    AnalyticalTool("production.throughput", "Calculate capacity after availability and utilization factors.", ThroughputInput, ThroughputOutput, throughput_handler),
    AnalyticalTool("production.mine_life", "Calculate theoretical mine life from ore inventory and effective feed.", MineLifeInput, MineLifeOutput, mine_life_handler),
    AnalyticalTool("production.schedule", "Build an annual resource-depletion schedule with optional ramp-up.", ScheduleInput, ScheduleOutput, schedule_handler),
    AnalyticalTool("production.bottleneck", "Find the smallest of comparable operational capacities.", BottleneckInput, BottleneckOutput, bottleneck_handler),
    AnalyticalTool("production.compare_scenarios", "Compare mine life and steady-state recovered Mn across scenarios.", CompareScenariosInput, CompareScenariosOutput, compare_handler),
    AnalyticalTool("production.sensitivity", "Vary reserve or capacity inputs independently and recalculate mine life.", ProductionSensitivityInput, ProductionSensitivityOutput, production_sensitivity_handler),
]

TOOL_REGISTRY: dict[str, AnalyticalTool] = {tool.name: tool for tool in _TOOLS}


def get_tool(name: str) -> AnalyticalTool:
    """Get a registered tool by its stable public name."""
    try:
        return TOOL_REGISTRY[name]
    except KeyError as exc:
        raise KeyError(f"Unknown analytical tool {name!r}") from exc


def list_tools() -> list[dict]:
    """Return tool metadata and JSON schemas for API/agent integration."""
    return [
        {
            "name": tool.name,
            "description": tool.description,
            "input_schema": tool.input_schema.model_json_schema(),
            "output_schema": tool.output_schema.model_json_schema(),
        }
        for tool in _TOOLS
    ]
