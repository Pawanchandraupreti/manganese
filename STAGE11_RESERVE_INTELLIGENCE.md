# Stage 11 — Reserve Intelligence Workspace

## Delivered

- Added a project Reserve Intelligence section with persisted drill-hole and assay evidence, sample counts, Mn grade mean/median/range/population deviation, and sample-length-weighted Mn grade.
- Added a deterministic low/base/high scenario calculator and one-factor sensitivity. Users supply area, thickness, density, Mn grade, recovery, and sensitivity range. Saved mining-boundary area can be selected as an input; it is never treated as a reserve estimate by itself.
- Added result cards for volume, ore tonnes, contained Mn, recoverable Mn, formula provenance, input/output units, assumptions, classification limits, and scenario-specific inputs.
- Added persisted assessment list, save, and delete. Snapshot payload retains inputs, outputs, sensitivity, formulas, units, and assumptions. It is stored as `unclassified_scenario`; confidence score is explicitly zero because the deterministic scenario calculator does not infer confidence.
- Added authenticated allowlisted reserve analytical-tool endpoints and project-scoped reserve-assessment CRUD endpoints. Save validates the low/base/high structure and its unclassified classification; project role checks use existing project access controls.

## Verification

- Frontend `npm run build` passed (TypeScript and Vite production build).
- Full backend suite passed: `50 passed`.
- New reserve API tests cover exact deterministic outputs, assay statistics/missing values, invalid grade rejection, analytical-tool allowlisting, assessment persistence, and project access restrictions.
- `npm audit --audit-level=moderate` passed with zero vulnerabilities.

## Limits

- The high/low defaults vary user-entered area and thickness by ±20%; they are illustrative scenarios and not statistical confidence intervals.
- Sample statistics describe stored assays only. Length weighting uses interval length and does not model density, spatial support, geological continuity, dilution, or modifying factors.
- No certified resource classification, geostatistical interpolation, block model, cutoff optimization, or economic reserve assessment is performed.
- Grade chart visualization is not included; exact descriptive statistics and assay records are displayed in this stage.
