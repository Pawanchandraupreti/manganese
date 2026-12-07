# User guide

## First session

1. Start the application using [Deployment and operations](DEPLOYMENT.md) or the local development steps in [README.md](README.md).
2. Open the frontend and choose **Create an account**. Registration is self-service; the application does not include a default account.
3. Create a project from the Projects view. Open it to access its datasets, map, evidence, reserve, production, workflow, knowledge, memory, reports, and observability workspaces.
4. Project owners and editors can add or change records. Viewers can inspect project records but cannot write.

## Add spatial data

From a project, open **Datasets**, select a GeoJSON, CSV, KML, Shapefile ZIP, XLSX, or XLSM file, and upload it. Processing starts asynchronously. Wait for the dataset state to become **ready**, then open the map to view normalized spatial features. Nonspatial tables remain available as tabular datasets. See [Data ingestion](DATA_INGESTION.md) for CRS behavior, file constraints, and supported formats. Raster files are not supported.

The [synthetic example](examples/demo_drill_assays.geojson) is suitable for a first upload. It is invented test data, uses points around `[0, 0]`, and does not refer to a real deposit. Deleting a dataset removes its retained upload and normalized output.

## Enter geological evidence

Use the project **Evidence** view to add drill-hole collar and sample interval records. Coordinates are longitude/latitude in WGS84. Mn and other assay values are percentages; sample depths and interval lengths are in metres. The dataset upload and drill-hole/sample records are distinct APIs; uploading a CSV/GeoJSON does not automatically create drill-hole or assay records.

## Run a deterministic agent workflow

1. Open the project **Workflows** tab and configure a workflow.
2. Choose a specialized agent, provide a JSON object matching the agent's input shape, and start the workflow. The Reserve evidence example accepts `request` and `assay_grades_mn_percent`.
3. For a reproducible example, copy the single task's `input_data` from [demo_workflow.json](examples/demo_workflow.json) into the Reserve evidence task input editor. Add an approval checkpoint if a human should review before a task runs.
4. Follow task states in the run view. Open the execution trace to inspect deterministic tool inputs, formulas/provenance, outputs, logs, and validation checks. Independent tasks can run concurrently; dependent tasks wait for their declared dependencies.

The sample workflow submits assay values explicitly. The workflow service does not currently select or transform uploaded project datasets into agent input. Demo LLM mode avoids provider calls and clearly reports that interpretation is unavailable; deterministic tools can still run.

## Reserve and production workspaces

Reserve assessments use explicit dimensions and assumptions to calculate unclassified scenarios; they do not certify resources or reserves. Review the units, formulas, assumptions, and evidence notes with each result. Production scenarios calculate throughput, recovery, schedules, and mine life from supplied operational assumptions. Keep assumptions and scenario outputs distinct from verified operating data.

## Knowledge, memory, and reports

Upload supported PDFs, DOCX, TXT, CSV, or Markdown files in the Knowledge workspace. Wait for extraction to finish before searching. Search responses include document references and excerpts; this feature uses deterministic local feature-hash vectors, not a transformer semantic model. Project memories are explicit notes that can preserve assumptions, decisions, risks, and findings for later workflows. Reports use persisted project evidence and export to PDF; review citations and limitations before external use.

## Account and session behavior

Settings shows provider configuration status without returning provider secrets. Theme preference and the JWT bearer token are stored in browser localStorage. Signing out clears the browser token; there is no server-side token revocation endpoint. Use a private, trusted device and sign out when finished.
