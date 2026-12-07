"""Independent arithmetic and consistency checks for agent tool traces."""

from math import ceil, isclose, isfinite
from statistics import mean, median, pstdev
from typing import Any, Literal

from pydantic import Field

from app.agents.agent_models import AgentRunContext, AgentToolCall
from app.agents.base import BaseAgent
from app.analytical_tools.base import AnalyticalModel


class ValidationAgentInput(AnalyticalModel):
    tool_calls: list[AgentToolCall] = Field(default_factory=list)
    unsupported_claims: list[str] = Field(default_factory=list)
    known_missing_evidence: list[str] = Field(default_factory=list)


class ValidationCheck(AnalyticalModel):
    check_id: str
    severity: Literal["passed", "failed", "warning"]
    statement: str
    tool_name: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class ValidationAgentOutput(AnalyticalModel):
    overall_status: Literal["passed", "failed", "warning"]
    checks_passed: int
    checks_failed: int
    warnings: int
    checks: list[ValidationCheck]
    unsupported_claims: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    summary: str


class ValidationRiskAgent(BaseAgent):
    agent_id = "validation_risk"
    role = "Independent validation and risk reviewer"
    instructions = (
        "Independently recalculate supported arithmetic, verify units and consistency, "
        "and flag unsupported claims or missing evidence. Do not rely on generated narrative."
    )
    input_schema = ValidationAgentInput
    output_schema = ValidationAgentOutput
    allowed_tools: tuple[str, ...] = ()

    async def process(self, value: ValidationAgentInput, context: AgentRunContext) -> ValidationAgentOutput:
        checks: list[ValidationCheck] = []
        for call in value.tool_calls:
            checks.extend(_validate_tool_call(call))
        for index, claim in enumerate(value.unsupported_claims):
            checks.append(ValidationCheck(check_id=f"claim-{index + 1}", severity="warning",
                                          statement="Claim has no supplied measurement or source evidence.",
                                          details={"claim": claim}))
        for index, missing in enumerate(value.known_missing_evidence):
            checks.append(ValidationCheck(check_id=f"evidence-{index + 1}", severity="warning",
                                          statement="Required evidence is missing.", details={"missing": missing}))
        passed = sum(check.severity == "passed" for check in checks)
        failed = sum(check.severity == "failed" for check in checks)
        warnings = sum(check.severity == "warning" for check in checks)
        overall = "failed" if failed else "warning" if warnings or not checks else "passed"
        return ValidationAgentOutput(
            overall_status=overall,
            checks_passed=passed,
            checks_failed=failed,
            warnings=warnings,
            checks=checks,
            unsupported_claims=value.unsupported_claims,
            missing_evidence=value.known_missing_evidence,
            summary=f"Validated {len(checks)} items: {passed} passed, {failed} failed, {warnings} warnings.",
        )


def _passed(call: AgentToolCall, statement: str, **details: Any) -> ValidationCheck:
    return ValidationCheck(check_id=f"{call.tool_name}.consistency", severity="passed",
                           statement=statement, tool_name=call.tool_name, details=details)


def _failed(call: AgentToolCall, statement: str, **details: Any) -> ValidationCheck:
    return ValidationCheck(check_id=f"{call.tool_name}.consistency", severity="failed",
                           statement=statement, tool_name=call.tool_name, details=details)


def _close(reported: Any, expected: float, *, rel_tol: float = 1e-9, abs_tol: float = 1e-8) -> bool:
    try:
        return isfinite(float(reported)) and isclose(float(reported), expected, rel_tol=rel_tol, abs_tol=abs_tol)
    except (TypeError, ValueError):
        return False


def _validate_tool_call(call: AgentToolCall) -> list[ValidationCheck]:
    if call.status == "failed":
        return [_failed(call, "Analytical tool execution failed.", error=call.error or "unspecified")]
    if call.output is None or call.provenance is None:
        return [_failed(call, "Completed tool result is missing output or calculation provenance.")]
    if not call.provenance.formulas or not call.provenance.output_units:
        return [_failed(call, "Completed tool result lacks formulas or output units.")]
    try:
        check = _recompute(call)
    except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
        return [_failed(call, "Independent validation could not inspect tool result.", error=str(exc))]
    if check is None:
        return [ValidationCheck(check_id=f"{call.tool_name}.review", severity="warning",
                                statement="Tool provenance and schema are present, but this result type has no independent recomputation rule.",
                                tool_name=call.tool_name)]
    return [check]


def _recompute(call: AgentToolCall) -> ValidationCheck | None:
    inputs, output, name = call.input, call.output or {}, call.tool_name
    if name == "reserve.resource_estimate":
        area, thickness, density = (float(inputs[k]) for k in ("area_m2", "thickness_m", "density_t_per_m3"))
        grade, recovery = float(inputs["grade_mn_percent"]), float(inputs["recovery_percent"])
        volume = area * thickness
        ore = volume * density
        contained = ore * grade / 100
        recoverable = contained * recovery / 100
        estimate = output["estimate"]
        values = {"volume_m3": volume, "ore_tonnes": ore,
                  "contained_mn_tonnes": contained, "recoverable_mn_tonnes": recoverable}
        matches = all(_close(estimate.get(key), expected) for key, expected in values.items())
        return _passed(call, "Resource estimate equations were independently recomputed.", **values) if matches else _failed(
            call, "Reported resource estimate does not match the supplied inputs.", expected=values, reported=estimate)
    if name == "production.throughput":
        expected = (float(inputs["nominal_capacity_t_per_year"])
                    * float(inputs["availability_percent"]) / 100
                    * float(inputs["utilization_percent"]) / 100)
        reported = output["effective_capacity_t_per_year"]
        return _passed(call, "Effective capacity matches the independent calculation.", expected=expected) if _close(reported, expected) else _failed(
            call, "Effective capacity does not match nominal capacity and operating factors.",
            expected=expected, reported=reported)
    if name == "production.mine_life":
        capacity = (float(inputs["nominal_capacity_t_per_year"])
                    * float(inputs["availability_percent"]) / 100
                    * float(inputs["utilization_percent"]) / 100)
        expected = float(inputs["ore_resource_tonnes"]) / capacity
        reported = output["mine_life_years"]
        whole = output["whole_operating_years"] == ceil(expected)
        return _passed(call, "Mine life and whole-year value were independently checked.", expected_years=expected) if _close(reported, expected) and whole else _failed(
            call, "Mine-life result is inconsistent with ore inventory or effective capacity.",
            expected_years=expected, reported_years=reported)
    if name == "production.schedule":
        capacity = (float(inputs["nominal_capacity_t_per_year"])
                    * float(inputs["availability_percent"]) / 100
                    * float(inputs["utilization_percent"]) / 100)
        remaining = float(inputs["ore_resource_tonnes"])
        expected_total_ore = expected_total_mn = 0.0
        schedule = output["schedule"]
        valid = True
        for year_index, year in enumerate(schedule):
            ramp_values = inputs.get("ramp_up_percent_by_year", [])
            ramp = float(ramp_values[year_index]) / 100 if year_index < len(ramp_values) else 1.0
            expected_ore = min(remaining, capacity * ramp)
            expected_mn = expected_ore * float(inputs["ore_grade_mn_percent"]) / 100 * float(inputs["recovery_percent"]) / 100
            remaining = max(0.0, remaining - expected_ore)
            valid = valid and _close(year["ore_mined_tonnes"], expected_ore)
            valid = valid and _close(year["manganese_recovered_tonnes"], expected_mn)
            valid = valid and _close(year["resource_remaining_tonnes"], remaining)
            expected_total_ore += expected_ore
            expected_total_mn += expected_mn
        valid = valid and _close(output["total_ore_mined_tonnes"], expected_total_ore)
        valid = valid and _close(output["total_manganese_recovered_tonnes"], expected_total_mn)
        valid = valid and output["depleted"] == (remaining == 0)
        return _passed(call, "Annual feed, recovered Mn, remaining resource, and totals were independently checked.",
                       expected_total_ore_tonnes=expected_total_ore) if valid else _failed(
            call, "Production schedule contains inconsistent depletion or recovery values.",
            expected_total_ore_tonnes=expected_total_ore, reported_total_ore_tonnes=output.get("total_ore_mined_tonnes"))
    if name == "reserve.grade_statistics":
        grades = [float(item) for item in inputs["grades_mn_percent"] if item is not None]
        expected = {"mean_percent": mean(grades), "median_percent": median(grades),
                    "population_std_dev_percentage_points": pstdev(grades),
                    "minimum_percent": min(grades), "maximum_percent": max(grades),
                    "sample_count": len(grades)}
        valid = all(_close(output.get(key), val) if isinstance(val, float) else output.get(key) == val
                    for key, val in expected.items())
        return _passed(call, "Grade statistics were independently recomputed.", sample_count=len(grades)) if valid else _failed(
            call, "Grade statistics do not match the supplied assays.", expected=expected)
    if name == "reserve.weighted_grade":
        intervals = inputs["intervals"]
        weighted_sum = total_length = 0.0
        for interval in intervals:
            if interval["grade_mn_percent"] is not None:
                length = float(interval["depth_to_m"]) - float(interval["depth_from_m"])
                weighted_sum += float(interval["grade_mn_percent"]) * length
                total_length += length
        expected = weighted_sum / total_length
        reported = output["weighted_average_grade_mn_percent"]
        return _passed(call, "Interval-length-weighted grade was independently recomputed.", expected_percent=expected) if _close(reported, expected) else _failed(
            call, "Weighted grade does not match supplied intervals.", expected_percent=expected, reported_percent=reported)
    if name == "production.bottleneck":
        capacities = inputs["capacities_t_per_year"]
        expected_name, expected_capacity = min(capacities.items(), key=lambda item: (item[1], item[0]))
        valid = output["bottleneck"] == expected_name and _close(output["limiting_capacity_t_per_year"], expected_capacity)
        return _passed(call, "Bottleneck is the minimum supplied comparable capacity.", bottleneck=expected_name) if valid else _failed(
            call, "Bottleneck result does not match the minimum supplied capacity.", expected_bottleneck=expected_name)
    if name == "geospatial.geojson_quality":
        valid = output["valid"] == (len(output["issues"]) == 0)
        return _passed(call, "GeoJSON validity flag matches reported issue count.") if valid else _failed(
            call, "GeoJSON validity flag conflicts with reported issues.")
    if name == "geospatial.coordinate_quality":
        expected = int(output["total_count"]) - len(output["issues"])
        return _passed(call, "Coordinate valid count matches rejected row count.", valid_count=expected) if output["valid_count"] == expected else _failed(
            call, "Coordinate valid count does not match issue count.", expected=expected, reported=output["valid_count"])
    if name == "geospatial.spatial_clustering":
        labels = output["labels"]
        expected_noise = sum(label == -1 for label in labels)
        expected_clusters = len({label for label in labels if label > 0})
        valid = (len(labels) == len(inputs["coordinates"])
                 and output["noise_count"] == expected_noise
                 and output["cluster_count"] == expected_clusters)
        return _passed(call, "Cluster label length and cluster/noise counts are consistent.") if valid else _failed(
            call, "Cluster labels and reported counts are inconsistent.")
    if name == "geospatial.polygon_area":
        expected_km2 = float(output["area_m2"]) / 1_000_000
        valid = _close(output["area_km2"], expected_km2) and "+proj=laea" in output["projected_crs"]
        return _passed(call, "Area units and equal-area CRS metadata are consistent.", area_km2=expected_km2) if valid else _failed(
            call, "Area result has inconsistent units or projection metadata.")
    if name == "geospatial.drill_hole_distribution":
        count = len(inputs["coordinates"])
        valid = output["hole_count"] == count and (
            (count == 1 and output["mean_nearest_neighbor_m"] is None)
            or (count > 1 and output["mean_nearest_neighbor_m"] is not None
                and output["minimum_nearest_neighbor_m"] <= output["mean_nearest_neighbor_m"] <= output["maximum_nearest_neighbor_m"])
        )
        return _passed(call, "Drill-hole count and nearest-neighbour summary bounds are consistent.") if valid else _failed(
            call, "Drill-hole spacing summary is inconsistent with its input count.")
    if name == "geospatial.distance":
        valid = _close(output["distance_m"], float(output["distance_m"])) and output["distance_m"] >= 0 and "+proj=aeqd" in output["projected_crs"]
        return _passed(call, "Distance is finite, non-negative, and reports a metric projection.") if valid else _failed(
            call, "Distance result is invalid or lacks expected projection metadata.")
    if name == "geospatial.point_in_polygon":
        valid = isinstance(output.get("contained"), bool) and output.get("boundary_included") is True
        return _passed(call, "Point predicate is boolean and documents inclusive boundary behavior.") if valid else _failed(
            call, "Point-in-polygon result has invalid predicate metadata.")
    if name == "production.compare_scenarios":
        valid = True
        for source, scenario in zip(inputs["scenarios"], output["scenarios"], strict=True):
            capacity = (float(source["nominal_capacity_t_per_year"])
                        * float(source["availability_percent"]) / 100
                        * float(source["utilization_percent"]) / 100)
            life = float(source["ore_resource_tonnes"]) / capacity
            manganese = capacity * float(source["ore_grade_mn_percent"]) / 100 * float(source["recovery_percent"]) / 100
            valid = valid and scenario["name"] == source["name"] and _close(scenario["effective_capacity_t_per_year"], capacity)
            valid = valid and _close(scenario["mine_life_years"], life) and scenario["whole_operating_years"] == ceil(life)
            valid = valid and _close(scenario["annual_recovered_mn_tonnes_at_steady_state"], manganese)
        return _passed(call, "Scenario capacity, life, whole-year count, and steady-state Mn were recomputed.") if valid else _failed(
            call, "Scenario comparison values do not match their inputs.")
    return None
