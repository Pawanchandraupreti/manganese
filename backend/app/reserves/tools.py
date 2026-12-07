"""Deterministic, explicitly unit-labeled resource and sample calculations."""

from __future__ import annotations

from statistics import mean, median, pstdev
from typing import Any

from pydantic import BaseModel, Field

from app.analytical_tools.base import AnalyticalModel, ToolOutcome, ToolProvenance


class ResourceInput(AnalyticalModel):
    area_m2: float = Field(gt=0)
    thickness_m: float = Field(gt=0)
    density_t_per_m3: float = Field(gt=0)
    grade_mn_percent: float = Field(ge=0, le=100)
    recovery_percent: float = Field(ge=0, le=100)


class ResourceEstimate(AnalyticalModel):
    volume_m3: float
    ore_tonnes: float
    contained_mn_tonnes: float
    recoverable_mn_tonnes: float
    classification: str = "Unclassified calculation; not a certified mineral resource or reserve"


class ResourceEstimateOutput(AnalyticalModel):
    estimate: ResourceEstimate


class ResourceScenariosInput(AnalyticalModel):
    scenarios: dict[str, ResourceInput]


class ResourceScenariosOutput(AnalyticalModel):
    estimates: dict[str, ResourceEstimate]
    classification: str = "Unclassified calculation; scenarios are not certified resources or reserves"


class GradeStatisticsInput(AnalyticalModel):
    grades_mn_percent: list[float | None] = Field(min_length=1)


class GradeStatisticsOutput(AnalyticalModel):
    sample_count: int
    missing_count: int
    mean_percent: float
    median_percent: float
    population_std_dev_percentage_points: float
    minimum_percent: float
    maximum_percent: float


class SampleInterval(AnalyticalModel):
    depth_from_m: float = Field(ge=0)
    depth_to_m: float = Field(gt=0)
    grade_mn_percent: float | None = Field(default=None, ge=0, le=100)


class WeightedGradeInput(AnalyticalModel):
    intervals: list[SampleInterval] = Field(min_length=1)


class WeightedGradeOutput(AnalyticalModel):
    weighted_average_grade_mn_percent: float
    included_intervals: int
    excluded_missing_grade_intervals: int
    total_included_length_m: float


class DrillHoleSamples(AnalyticalModel):
    hole_id: str = Field(min_length=1)
    intervals: list[SampleInterval]


class DrillHoleSummaryInput(AnalyticalModel):
    holes: list[DrillHoleSamples] = Field(min_length=1)


class DrillHoleGradeSummary(AnalyticalModel):
    hole_id: str
    sample_count: int
    graded_sample_count: int
    mean_grade_mn_percent: float | None
    weighted_grade_mn_percent: float | None
    sampled_length_m: float


class DrillHoleSummaryOutput(AnalyticalModel):
    hole_count: int
    total_sample_count: int
    holes: list[DrillHoleGradeSummary]


class SensitivityInput(AnalyticalModel):
    base: ResourceInput
    variation_percent: float = Field(ge=0, le=100)


class SensitivityOutput(AnalyticalModel):
    base: ResourceEstimate
    sensitivities: dict[str, dict[str, ResourceEstimate]]
    variation_percent: float


def calculate_resource(value: ResourceInput) -> ResourceEstimate:
    """Calculate volume, ore tonnage, contained Mn, and recoverable Mn."""
    volume_m3 = value.area_m2 * value.thickness_m
    ore_tonnes = volume_m3 * value.density_t_per_m3
    contained = ore_tonnes * (value.grade_mn_percent / 100)
    recoverable = contained * (value.recovery_percent / 100)
    return ResourceEstimate(
        volume_m3=volume_m3,
        ore_tonnes=ore_tonnes,
        contained_mn_tonnes=contained,
        recoverable_mn_tonnes=recoverable,
    )


def resource_scenarios(scenarios: dict[str, ResourceInput]) -> ResourceScenariosOutput:
    expected = {"low", "base", "high"}
    if set(scenarios) != expected:
        raise ValueError("Provide exactly three named scenarios: low, base, and high")
    estimates = {name: calculate_resource(value) for name, value in scenarios.items()}
    return ResourceScenariosOutput(estimates=estimates)


def grade_statistics(grades: list[float | None]) -> GradeStatisticsOutput:
    present = []
    missing = 0
    for value in grades:
        if value is None:
            missing += 1
            continue
        if not 0 <= value <= 100:
            raise ValueError("Manganese grades must be percentages between 0 and 100")
        present.append(float(value))
    if not present:
        raise ValueError("At least one non-missing grade is required")
    return GradeStatisticsOutput(
        sample_count=len(present),
        missing_count=missing,
        mean_percent=mean(present),
        median_percent=median(present),
        population_std_dev_percentage_points=pstdev(present),
        minimum_percent=min(present),
        maximum_percent=max(present),
    )


def weighted_average_grade(intervals: list[SampleInterval]) -> WeightedGradeOutput:
    weighted_sum = 0.0
    total_length = 0.0
    included = 0
    missing = 0
    for interval in intervals:
        length = interval.depth_to_m - interval.depth_from_m
        if length <= 0:
            raise ValueError("Each sample interval must have depth_to_m greater than depth_from_m")
        if interval.grade_mn_percent is None:
            missing += 1
            continue
        weighted_sum += interval.grade_mn_percent * length
        total_length += length
        included += 1
    if total_length <= 0:
        raise ValueError("No graded interval with positive length is available")
    return WeightedGradeOutput(
        weighted_average_grade_mn_percent=weighted_sum / total_length,
        included_intervals=included,
        excluded_missing_grade_intervals=missing,
        total_included_length_m=total_length,
    )


def summarize_drill_holes(holes: list[DrillHoleSamples]) -> DrillHoleSummaryOutput:
    if len({hole.hole_id for hole in holes}) != len(holes):
        raise ValueError("Drill-hole identifiers must be unique")
    summaries: list[DrillHoleGradeSummary] = []
    total_samples = 0
    for hole in holes:
        if any(interval.depth_to_m <= interval.depth_from_m for interval in hole.intervals):
            raise ValueError(f"Drill hole {hole.hole_id!r} contains an invalid sample depth interval")
        stats_values = [item.grade_mn_percent for item in hole.intervals if item.grade_mn_percent is not None]
        weighted = weighted_average_grade(hole.intervals) if stats_values else None
        summaries.append(DrillHoleGradeSummary(
            hole_id=hole.hole_id,
            sample_count=len(hole.intervals),
            graded_sample_count=len(stats_values),
            mean_grade_mn_percent=mean(stats_values) if stats_values else None,
            weighted_grade_mn_percent=weighted.weighted_average_grade_mn_percent if weighted else None,
            sampled_length_m=weighted.total_included_length_m if weighted else 0.0,
        ))
        total_samples += len(hole.intervals)
    return DrillHoleSummaryOutput(hole_count=len(holes), total_sample_count=total_samples, holes=summaries)


def resource_sensitivity(base: ResourceInput, variation_percent: float) -> SensitivityOutput:
    if not 0 <= variation_percent <= 100:
        raise ValueError("variation_percent must be between 0 and 100")
    fraction = variation_percent / 100
    outputs: dict[str, dict[str, ResourceEstimate]] = {}
    for parameter in ("area_m2", "thickness_m", "density_t_per_m3", "grade_mn_percent", "recovery_percent"):
        base_value = getattr(base, parameter)
        lower = base_value * (1 - fraction)
        upper = base_value * (1 + fraction)
        if parameter.endswith("_percent"):
            lower = max(0, lower)
            upper = min(100, upper)
        low_input = base.model_copy(update={parameter: lower})
        high_input = base.model_copy(update={parameter: upper})
        outputs[parameter] = {"low": calculate_resource(low_input), "high": calculate_resource(high_input)}
    return SensitivityOutput(base=calculate_resource(base), sensitivities=outputs, variation_percent=variation_percent)


def _outcome(output: BaseModel, *, method: str, formulas: list[str], inputs: dict[str, Any],
             output_units: dict[str, str], assumptions: list[str] | None = None,
             input_units: dict[str, str] | None = None) -> ToolOutcome:
    return ToolOutcome(
        output=output,
        provenance=ToolProvenance(
            method=method,
            formulas=formulas,
            input_units=input_units or {},
            output_units=output_units,
            assumptions=assumptions or [],
            inputs=inputs,
        ),
    )


def resource_handler(value: ResourceInput) -> ToolOutcome:
    output = ResourceEstimateOutput(estimate=calculate_resource(value))
    return _outcome(
        output, method="Deterministic volume, tonnage, grade, and recovery equations",
        formulas=["volume_m3 = area_m2 * thickness_m", "ore_tonnes = volume_m3 * density_t_per_m3",
                  "contained_mn_tonnes = ore_tonnes * grade_mn_percent / 100",
                  "recoverable_mn_tonnes = contained_mn_tonnes * recovery_percent / 100"],
        inputs=value.model_dump(),
        input_units={"area_m2": "m^2", "thickness_m": "m", "density_t_per_m3": "t/m^3",
                     "grade_mn_percent": "% Mn by mass", "recovery_percent": "%"},
        output_units={"volume_m3": "m^3", "ore_tonnes": "t", "contained_mn_tonnes": "t Mn",
                      "recoverable_mn_tonnes": "t Mn"},
        assumptions=["Area and thickness represent the same modeled volume.",
                     "Density is dry in-situ tonnes per cubic metre.",
                     "This is a scenario calculation, not a code-compliant or certified resource/reserve."],
    )


def grade_statistics_handler(value: GradeStatisticsInput) -> ToolOutcome:
    output = grade_statistics(value.grades_mn_percent)
    return _outcome(output, method="Descriptive statistics over supplied non-missing assays",
                    formulas=["mean = sum(grades) / n", "population_std_dev = sqrt(sum((grade - mean)^2) / n)"],
                    inputs=value.model_dump(), input_units={"grades_mn_percent": "% Mn by mass"},
                    output_units={"mean_percent": "%", "median_percent": "%",
                                  "population_std_dev_percentage_points": "percentage points"},
                    assumptions=["Missing assays are excluded from statistics and counted separately."])


def weighted_grade_handler(value: WeightedGradeInput) -> ToolOutcome:
    output = weighted_average_grade(value.intervals)
    return _outcome(output, method="Sample-length-weighted arithmetic mean",
                    formulas=["weighted_grade_percent = sum(grade_percent * interval_length_m) / sum(interval_length_m)"],
                    inputs=value.model_dump(), input_units={"depth_from_m": "m", "depth_to_m": "m",
                                                             "grade_mn_percent": "% Mn by mass"},
                    output_units={"weighted_average_grade_mn_percent": "%", "total_included_length_m": "m"},
                    assumptions=["Interval length is used as the weight; density and spatial support are not applied.",
                                 "Missing-grade intervals are excluded."])


def drill_hole_summary_handler(value: DrillHoleSummaryInput) -> ToolOutcome:
    output = summarize_drill_holes(value.holes)
    return _outcome(output, method="Per-hole descriptive and sample-length-weighted grade summaries",
                    formulas=["hole_mean_grade = mean(non_missing_sample_grades)",
                              "hole_weighted_grade = sum(grade * interval_length) / sum(included_interval_length)"],
                    inputs=value.model_dump(), input_units={"depth_from_m": "m", "depth_to_m": "m",
                    "grade_mn_percent": "% Mn by mass"}, output_units={"grade": "% Mn by mass",
                    "sampled_length_m": "m", "sample_count": "samples"},
                    assumptions=["Samples are grouped by caller-supplied hole ID.",
                                 "This summary does not estimate spatial continuity or mineral classification."])


def scenarios_handler(value: ResourceScenariosInput) -> ToolOutcome:
    output = resource_scenarios(value.scenarios)
    return _outcome(output, method="Same deterministic resource equations applied independently per scenario",
                    formulas=["each scenario uses volume = area * thickness; ore = volume * density; Mn = ore * grade fraction"],
                    inputs={name: item.model_dump() for name, item in value.scenarios.items()},
                    input_units={"area_m2": "m^2", "thickness_m": "m", "density_t_per_m3": "t/m^3",
                                 "grade_mn_percent": "%", "recovery_percent": "%"},
                    output_units={"tonnage": "t", "grade": "%"},
                    assumptions=["Low/base/high values are user-provided scenarios, not confidence categories."])


def sensitivity_handler(value: SensitivityInput) -> ToolOutcome:
    output = resource_sensitivity(value.base, value.variation_percent)
    return _outcome(output, method="One-variable-at-a-time deterministic sensitivity",
                    formulas=["low = base_value * (1 - variation_percent / 100)",
                              "high = base_value * (1 + variation_percent / 100)"],
                    inputs=value.model_dump(), input_units={"variation_percent": "%"},
                    output_units={"resource_tonnage": "t", "manganese_tonnage": "t Mn"},
                    assumptions=["Each parameter is varied independently; combined probabilistic uncertainty is not estimated.",
                                 "Percentage values are clipped to the physical range 0 to 100."])
