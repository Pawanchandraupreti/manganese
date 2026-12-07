"""Deterministic production capacity, depletion, scheduling, and sensitivity tools."""

from __future__ import annotations

from math import ceil
from typing import Any

from pydantic import BaseModel, Field

from app.analytical_tools.base import AnalyticalModel, ToolOutcome, ToolProvenance


class ThroughputInput(AnalyticalModel):
    nominal_capacity_t_per_year: float = Field(gt=0)
    availability_percent: float = Field(ge=0, le=100)
    utilization_percent: float = Field(ge=0, le=100)


class ThroughputOutput(AnalyticalModel):
    effective_capacity_t_per_year: float
    availability_fraction: float
    utilization_fraction: float


class MineLifeInput(ThroughputInput):
    ore_resource_tonnes: float = Field(gt=0)


class MineLifeOutput(AnalyticalModel):
    effective_capacity_t_per_year: float
    mine_life_years: float
    whole_operating_years: int


class ScheduleInput(MineLifeInput):
    ore_grade_mn_percent: float = Field(ge=0, le=100)
    recovery_percent: float = Field(ge=0, le=100)
    ramp_up_percent_by_year: list[float] = Field(default_factory=list)
    maximum_years: int = Field(default=1000, ge=1, le=10000)


class ProductionYear(AnalyticalModel):
    year: int
    ore_mined_tonnes: float
    manganese_recovered_tonnes: float
    resource_remaining_tonnes: float


class ScheduleOutput(AnalyticalModel):
    schedule: list[ProductionYear]
    total_ore_mined_tonnes: float
    total_manganese_recovered_tonnes: float
    mine_life_years: int
    depleted: bool


class BottleneckInput(AnalyticalModel):
    capacities_t_per_year: dict[str, float]


class BottleneckOutput(AnalyticalModel):
    bottleneck: str
    limiting_capacity_t_per_year: float
    ranked_capacities_t_per_year: list[dict[str, Any]]


class ScenarioInput(AnalyticalModel):
    name: str = Field(min_length=1, max_length=100)
    ore_resource_tonnes: float = Field(gt=0)
    nominal_capacity_t_per_year: float = Field(gt=0)
    availability_percent: float = Field(ge=0, le=100)
    utilization_percent: float = Field(ge=0, le=100)
    ore_grade_mn_percent: float = Field(ge=0, le=100)
    recovery_percent: float = Field(ge=0, le=100)


class CompareScenariosInput(AnalyticalModel):
    scenarios: list[ScenarioInput] = Field(min_length=1)


class ScenarioResult(AnalyticalModel):
    name: str
    effective_capacity_t_per_year: float
    mine_life_years: float
    whole_operating_years: int
    annual_recovered_mn_tonnes_at_steady_state: float


class CompareScenariosOutput(AnalyticalModel):
    scenarios: list[ScenarioResult]


class ProductionSensitivityInput(AnalyticalModel):
    ore_resource_tonnes: float = Field(gt=0)
    nominal_capacity_t_per_year: float = Field(gt=0)
    availability_percent: float = Field(ge=0, le=100)
    utilization_percent: float = Field(ge=0, le=100)
    variation_percent: float = Field(ge=0, le=100)


class ProductionSensitivityOutput(AnalyticalModel):
    base_mine_life_years: float
    sensitivity_by_parameter: dict[str, dict[str, float | None]]
    variation_percent: float


def calculate_throughput(value: ThroughputInput) -> ThroughputOutput:
    availability = value.availability_percent / 100
    utilization = value.utilization_percent / 100
    return ThroughputOutput(
        effective_capacity_t_per_year=value.nominal_capacity_t_per_year * availability * utilization,
        availability_fraction=availability,
        utilization_fraction=utilization,
    )


def calculate_mine_life(value: MineLifeInput) -> MineLifeOutput:
    throughput = calculate_throughput(value).effective_capacity_t_per_year
    if throughput <= 0:
        raise ValueError("Effective throughput is zero; mine life cannot be calculated")
    mine_life = value.ore_resource_tonnes / throughput
    return MineLifeOutput(
        effective_capacity_t_per_year=throughput,
        mine_life_years=mine_life,
        whole_operating_years=ceil(mine_life),
    )


def schedule_production(value: ScheduleInput) -> ScheduleOutput:
    for factor in value.ramp_up_percent_by_year:
        if not 0 < factor <= 100:
            raise ValueError("Ramp-up percentages must be greater than 0 and at most 100")
    capacity = calculate_throughput(value).effective_capacity_t_per_year
    if capacity <= 0:
        raise ValueError("Effective throughput is zero; production cannot be scheduled")
    remaining = value.ore_resource_tonnes
    records: list[ProductionYear] = []
    total_mn = 0.0
    for year in range(1, value.maximum_years + 1):
        ramp = value.ramp_up_percent_by_year[year - 1] / 100 if year <= len(value.ramp_up_percent_by_year) else 1.0
        resource_before_year = remaining
        mined = min(resource_before_year, capacity * ramp)
        recovered = mined * (value.ore_grade_mn_percent / 100) * (value.recovery_percent / 100)
        remaining = max(0.0, remaining - mined)
        total_mn += recovered
        records.append(ProductionYear(year=year, ore_mined_tonnes=mined,
                                      manganese_recovered_tonnes=recovered,
                                      resource_remaining_tonnes=remaining))
        if mined == resource_before_year:
            remaining = 0.0
            records[-1].resource_remaining_tonnes = 0.0
            break
    depleted = remaining == 0
    if not depleted:
        raise ValueError(f"Resource is not depleted within maximum_years={value.maximum_years}")
    return ScheduleOutput(
        schedule=records,
        total_ore_mined_tonnes=sum(item.ore_mined_tonnes for item in records),
        total_manganese_recovered_tonnes=total_mn,
        mine_life_years=len(records),
        depleted=True,
    )


def bottleneck(capacities: dict[str, float]) -> BottleneckOutput:
    if not capacities:
        raise ValueError("Provide at least one operational capacity")
    for name, capacity in capacities.items():
        if not name.strip() or capacity <= 0:
            raise ValueError("Capacity names must be non-empty and capacities must be positive")
    ranked = sorted(capacities.items(), key=lambda item: (item[1], item[0]))
    return BottleneckOutput(
        bottleneck=ranked[0][0],
        limiting_capacity_t_per_year=ranked[0][1],
        ranked_capacities_t_per_year=[{"name": name, "capacity_t_per_year": capacity} for name, capacity in ranked],
    )


def compare_scenarios(scenarios: list[ScenarioInput | dict[str, Any]]) -> CompareScenariosOutput:
    scenarios = [ScenarioInput.model_validate(scenario) for scenario in scenarios]
    if len({scenario.name for scenario in scenarios}) != len(scenarios):
        raise ValueError("Scenario names must be unique")
    results = []
    for scenario in scenarios:
        input_value = MineLifeInput(
            nominal_capacity_t_per_year=scenario.nominal_capacity_t_per_year,
            availability_percent=scenario.availability_percent,
            utilization_percent=scenario.utilization_percent,
            ore_resource_tonnes=scenario.ore_resource_tonnes,
        )
        life = calculate_mine_life(input_value)
        annual_mn = (life.effective_capacity_t_per_year * scenario.ore_grade_mn_percent / 100
                     * scenario.recovery_percent / 100)
        results.append(ScenarioResult(name=scenario.name,
                                      effective_capacity_t_per_year=life.effective_capacity_t_per_year,
                                      mine_life_years=life.mine_life_years,
                                      whole_operating_years=life.whole_operating_years,
                                      annual_recovered_mn_tonnes_at_steady_state=annual_mn))
    return CompareScenariosOutput(scenarios=results)


def production_sensitivity(value: ProductionSensitivityInput) -> ProductionSensitivityOutput:
    fraction = value.variation_percent / 100
    base = MineLifeInput(ore_resource_tonnes=value.ore_resource_tonnes,
                         nominal_capacity_t_per_year=value.nominal_capacity_t_per_year,
                         availability_percent=value.availability_percent,
                         utilization_percent=value.utilization_percent)
    base_life = calculate_mine_life(base).mine_life_years
    output: dict[str, dict[str, float]] = {}
    for parameter in ("ore_resource_tonnes", "nominal_capacity_t_per_year", "availability_percent", "utilization_percent"):
        original = getattr(value, parameter)
        low = original * (1 - fraction)
        high = original * (1 + fraction)
        if parameter.endswith("_percent"):
            low = max(0, low)
            high = min(100, high)
        lives: dict[str, float | None] = {}
        for label, changed in (("low", low), ("high", high)):
            changed_input = base.model_copy(update={parameter: changed})
            try:
                lives[label] = calculate_mine_life(changed_input).mine_life_years
            except ValueError:
                lives[label] = None
        output[parameter] = lives
    return ProductionSensitivityOutput(base_mine_life_years=base_life,
                                       sensitivity_by_parameter=output,
                                       variation_percent=value.variation_percent)


def _outcome(output: BaseModel, *, method: str, formulas: list[str], inputs: dict[str, Any],
             output_units: dict[str, str], input_units: dict[str, str],
             assumptions: list[str] | None = None) -> ToolOutcome:
    return ToolOutcome(output=output, provenance=ToolProvenance(
        method=method, formulas=formulas, input_units=input_units, output_units=output_units,
        assumptions=assumptions or [], inputs=inputs))


def throughput_handler(value: ThroughputInput) -> ToolOutcome:
    return _outcome(calculate_throughput(value), method="Availability and utilization adjusted nominal capacity",
                    formulas=["effective_capacity_t_per_year = nominal_capacity * availability_fraction * utilization_fraction"],
                    inputs=value.model_dump(), input_units={"nominal_capacity_t_per_year": "t ore/year",
                    "availability_percent": "%", "utilization_percent": "%"},
                    output_units={"effective_capacity_t_per_year": "t ore/year"})


def mine_life_handler(value: MineLifeInput) -> ToolOutcome:
    return _outcome(calculate_mine_life(value), method="Resource divided by effective annual feed capacity",
                    formulas=["effective_capacity = nominal_capacity * availability_fraction * utilization_fraction",
                              "mine_life_years = ore_resource_tonnes / effective_capacity"],
                    inputs=value.model_dump(), input_units={"ore_resource_tonnes": "t ore",
                    "nominal_capacity_t_per_year": "t ore/year", "availability_percent": "%",
                    "utilization_percent": "%"}, output_units={"mine_life_years": "years",
                    "whole_operating_years": "years", "effective_capacity_t_per_year": "t ore/year"},
                    assumptions=["Throughput and resource use the same ore-tonne basis."])


def schedule_handler(value: ScheduleInput) -> ToolOutcome:
    output = schedule_production(value)
    return _outcome(output, method="Annual deterministic resource depletion schedule",
                    formulas=["annual_mined = min(resource_remaining, effective_capacity * ramp_fraction)",
                              "annual_recovered_mn = annual_mined * grade_fraction * recovery_fraction"],
                    inputs=value.model_dump(), input_units={"ore_resource_tonnes": "t ore",
                    "nominal_capacity_t_per_year": "t ore/year", "availability_percent": "%",
                    "utilization_percent": "%", "ore_grade_mn_percent": "% Mn by mass",
                    "recovery_percent": "%"}, output_units={"ore_mined_tonnes": "t ore/year",
                    "manganese_recovered_tonnes": "t Mn/year", "resource_remaining_tonnes": "t ore"},
                    assumptions=["Ramp-up list supplies each initial year's capacity factor; subsequent years use 100%.",
                                 "No dilution, losses, cutoff constraints, costs, or calendar delays are modeled."])


def bottleneck_handler(value: BottleneckInput) -> ToolOutcome:
    output = bottleneck(value.capacities_t_per_year)
    return _outcome(output, method="Minimum supplied operating capacity",
                    formulas=["limiting_capacity = min(capacity_i)"], inputs=value.model_dump(),
                    input_units={"capacities_t_per_year": "t/year"},
                    output_units={"limiting_capacity_t_per_year": "t/year"},
                    assumptions=["Capacity entries are comparable on the same material and time basis."])


def compare_handler(value: CompareScenariosInput) -> ToolOutcome:
    output = compare_scenarios(value.scenarios)
    return _outcome(output, method="Consistent throughput, grade, and recovery equations per scenario",
                    formulas=["effective_capacity = nominal * availability * utilization",
                              "mine_life = resource / effective_capacity",
                              "annual_recovered_mn = effective_capacity * grade * recovery"],
                    inputs=value.model_dump(), input_units={"ore_resource_tonnes": "t ore",
                    "nominal_capacity_t_per_year": "t ore/year", "grade_mn_percent": "%",
                    "recovery_percent": "%"}, output_units={"mine_life_years": "years",
                    "annual_recovered_mn_tonnes_at_steady_state": "t Mn/year"},
                    assumptions=["Steady-state annual recovered manganese; ramp-up is not included."])


def sensitivity_handler(value: ProductionSensitivityInput) -> ToolOutcome:
    output = production_sensitivity(value)
    return _outcome(output, method="One-variable-at-a-time deterministic mine-life sensitivity",
                    formulas=["mine_life = resource / (nominal_capacity * availability * utilization)"],
                    inputs=value.model_dump(), input_units={"resource": "t ore", "capacity": "t ore/year",
                    "availability_percent": "%", "utilization_percent": "%", "variation_percent": "%"},
                    output_units={"mine_life_years": "years"},
                    assumptions=["Each input is varied independently; no probability distribution is inferred.",
                                 "A None mine-life result means zero effective throughput prevents calculation."])
