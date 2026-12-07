# Stage 12 — Production Planning Workspace

## Delivered

- Added a project Production planning tab with saved scenario creation, editing, recalculation, deletion, and read-only viewing for project viewers.
- Captures ore resource tonnes, nominal ore capacity, availability, utilization, manganese grade, and recovery, plus a scenario name and description. Users can copy a base ore-tonnage value from a saved reserve-assessment snapshot; the UI calls out that this is a planning input that the user must verify.
- Shows effective capacity, theoretical mine life, steady-state recovered manganese, saved calculation formulas, units, and assumptions.
- Added multi-case comparison using saved scenario inputs, a year-by-year deterministic resource-depletion schedule with initial ramp-up percentages, a chart and schedule table, and one-factor mine-life sensitivity.
- Enabled the authenticated analytical-tool API allowlist for production tools alongside reserve tools. Production scenario records remain project-scoped through existing access checks.
- Added explicit UI and method notes that these calculations are deterministic planning scenarios and do not establish reserves, forecasts, or economic viability.

## Verification

- `frontend`: `npm run build` passed (TypeScript and Vite production build). Vite reports a large MapLibre explorer chunk, a pre-existing bundle-size optimization warning.
- `backend`: focused Stage 12 and reserve API checks passed (`2 passed`). The complete backend suite then passed (`51 passed`, 2 third-party deprecation warnings). The new integration test exercises scenario persistence and calculation, comparison, schedule depletion, sensitivity, invalid ramp-up rejection, and project access restrictions.
- npm audit was not rerun because Stage 12 added no dependencies; Stage 11's audit passed with zero vulnerabilities.

## Formulas and limits

- Effective capacity = nominal capacity × availability fraction × utilization fraction.
- Theoretical mine life = ore-resource tonnes ÷ effective capacity.
- Steady-state recovered Mn = effective capacity × grade fraction × recovery fraction.
- Scheduling applies the supplied ramp-up percentages to the initial years, then uses 100% of effective capacity until the entered ore inventory is depleted. Schedule length is capped by the tool's `maximum_years` input.
- Sensitivity changes ore inventory, nominal capacity, availability, and utilization independently; it does not infer distributions or probabilities.
- Grade and recovery remain constant. Dilution, losses, cutoff constraints, costs, calendar delays, and reserve classification are not modeled. Inputs are user-supplied planning assumptions, not verified operational or classified resource data.
