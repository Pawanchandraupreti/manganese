"""Agent that inspects supplied geospatial evidence through spatial tools."""

from typing import Any

from pydantic import Field

from app.agents.agent_models import AgentFinding, AgentInterpretation, AgentRunContext
from app.agents.base import BaseAgent
from app.analytical_tools.base import AnalyticalModel
from app.geospatial.tools import Coordinate


class GeospatialAgentInput(AnalyticalModel):
    request: str = Field(min_length=1, max_length=4000)
    boundary_geojson: dict[str, Any] | None = None
    drill_hole_coordinates: list[Any] | None = None
    cluster_radius_m: float | None = Field(default=None, gt=0)


class GeospatialAgentOutput(AnalyticalModel):
    summary: str
    findings: list[AgentFinding] = Field(default_factory=list)
    analyses: dict[str, dict[str, Any]] = Field(default_factory=dict)
    interpretation: AgentInterpretation | None = None


class GeospatialAgent(BaseAgent):
    agent_id = "geospatial_analyst"
    role = "Geospatial analyst"
    instructions = (
        "Analyze only supplied spatial data. Use registered geospatial tools for measurements. "
        "Separate calculated spatial values from interpretations and report invalid or missing inputs."
    )
    input_schema = GeospatialAgentInput
    output_schema = GeospatialAgentOutput
    allowed_tools = (
        "geospatial.geojson_quality", "geospatial.polygon_area", "geospatial.coordinate_quality",
        "geospatial.drill_hole_distribution", "geospatial.spatial_clustering",
    )

    async def process(self, value: GeospatialAgentInput, context: AgentRunContext) -> GeospatialAgentOutput:
        analyses: dict[str, dict[str, Any]] = {}
        findings: list[AgentFinding] = []

        if value.boundary_geojson is not None:
            quality = await self.execute_tool(
                "geospatial.geojson_quality", {"geojson": value.boundary_geojson}, context
            )
            if quality.status == "completed" and quality.output is not None:
                analyses["geojson_quality"] = quality.output
                if quality.output["valid"]:
                    findings.append(AgentFinding(
                        evidence_class="calculated",
                        statement="Supplied boundary passed GeoJSON coordinate and topology checks.",
                        values={"feature_count": quality.output["feature_count"],
                                "geometry_types": quality.output["geometry_types"]},
                        source_tool=quality.tool_name,
                    ))
                    area = await self.execute_tool(
                        "geospatial.polygon_area", {"geojson": value.boundary_geojson}, context
                    )
                    if area.status == "completed" and area.output is not None:
                        analyses["boundary_area"] = area.output
                        findings.append(AgentFinding(
                            evidence_class="calculated",
                            statement="Area calculated from the supplied polygon in a local equal-area projection.",
                            values={"area_m2": area.output["area_m2"], "area_km2": area.output["area_km2"]},
                            source_tool=area.tool_name,
                        ))
                    else:
                        findings.append(AgentFinding(evidence_class="warning",
                                                     statement=area.error or "Boundary area could not be calculated.",
                                                     source_tool=area.tool_name))
                else:
                    findings.append(AgentFinding(
                        evidence_class="warning",
                        statement="Boundary quality checks found issues; area was not calculated.",
                        values={"issues": quality.output["issues"]}, source_tool=quality.tool_name,
                    ))
            else:
                findings.append(AgentFinding(evidence_class="warning",
                                             statement=quality.error or "Boundary validation failed.",
                                             source_tool=quality.tool_name))

        if value.drill_hole_coordinates is not None:
            quality = await self.execute_tool(
                "geospatial.coordinate_quality", {"coordinates": value.drill_hole_coordinates}, context
            )
            if quality.status == "completed" and quality.output is not None:
                analyses["coordinate_quality"] = quality.output
                if quality.output["issues"]:
                    findings.append(AgentFinding(
                        evidence_class="warning",
                        statement="Some drill-hole coordinates are missing or invalid and were excluded from spatial summaries.",
                        values={"issues": quality.output["issues"], "valid_count": quality.output["valid_count"]},
                        source_tool=quality.tool_name,
                    ))
                valid_coordinates = [
                    Coordinate.model_validate(point) for point in value.drill_hole_coordinates
                    if _valid_coordinate(point)
                ]
                if valid_coordinates:
                    distribution = await self.execute_tool(
                        "geospatial.drill_hole_distribution",
                        {"coordinates": [point.model_dump() for point in valid_coordinates]}, context,
                    )
                    if distribution.status == "completed" and distribution.output is not None:
                        analyses["drill_hole_distribution"] = distribution.output
                        findings.append(AgentFinding(
                            evidence_class="calculated",
                            statement="Nearest-neighbour spacing was calculated for valid supplied drill-hole collars.",
                            values={"hole_count": distribution.output["hole_count"],
                                    "mean_nearest_neighbor_m": distribution.output["mean_nearest_neighbor_m"]},
                            source_tool=distribution.tool_name,
                        ))
                    else:
                        findings.append(AgentFinding(evidence_class="warning",
                                                     statement=distribution.error or "Drill-hole spacing failed.",
                                                     source_tool=distribution.tool_name))
                    if value.cluster_radius_m is not None:
                        clusters = await self.execute_tool(
                            "geospatial.spatial_clustering",
                            {"coordinates": [point.model_dump() for point in valid_coordinates],
                             "radius_m": value.cluster_radius_m}, context,
                        )
                        if clusters.status == "completed" and clusters.output is not None:
                            analyses["spatial_clusters"] = clusters.output
                            findings.append(AgentFinding(
                                evidence_class="calculated",
                                statement="DBSCAN point clusters were calculated using the supplied radius.",
                                values={"cluster_count": clusters.output["cluster_count"],
                                        "noise_count": clusters.output["noise_count"],
                                        "radius_m": value.cluster_radius_m},
                                source_tool=clusters.tool_name,
                            ))
                        else:
                            findings.append(AgentFinding(evidence_class="warning",
                                                         statement=clusters.error or "Spatial clustering failed.",
                                                         source_tool=clusters.tool_name))
                else:
                    findings.append(AgentFinding(evidence_class="warning",
                                                 statement="No valid drill-hole coordinates were available for spatial analysis."))
            else:
                findings.append(AgentFinding(evidence_class="warning",
                                             statement=quality.error or "Coordinate quality check failed.",
                                             source_tool=quality.tool_name))

        if not findings:
            findings.append(AgentFinding(evidence_class="warning",
                                         statement="No spatial measurements were supplied; no spatial calculation was performed."))
        completed = sum(call.status == "completed" for call in context.tool_calls)
        interpretation = await self.interpret(
            {"request": value.request, "findings": [item.model_dump(mode="json") for item in findings],
             "tool_names": sorted({call.tool_name for call in context.tool_calls})},
            AgentInterpretation, context,
        )
        return GeospatialAgentOutput(
            summary=f"Completed {completed} geospatial tool calls for the supplied evidence.",
            findings=findings,
            analyses=analyses,
            interpretation=interpretation,
        )


def _valid_coordinate(value: Any) -> bool:
    try:
        Coordinate.model_validate(value)
        return True
    except Exception:
        return False
