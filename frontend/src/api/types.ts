export interface User {
  id: string;
  email: string;
  name: string;
  full_name?: string | null;
  role: string;
  is_active: boolean;
  created_at: string;
}

export interface Project {
  id: string;
  name: string;
  description: string | null;
  location?: string | null;
  owner_id: string;
  status: "active" | "archived";
  config: Record<string, unknown> | null;
  membership_role: "owner" | "editor" | "viewer";
  created_at: string;
  updated_at: string;
}

export interface ProjectSummary {
  project: Project;
  mining_areas: number;
  datasets: number;
  drill_holes: number;
  geological_samples: number;
  spatial_layers: number;
}

export interface Dataset {
  id: string;
  project_id: string;
  name: string;
  type: string;
  file_name: string;
  file_size: number | null;
  status: string;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface MiningArea {
  id: string;
  project_id: string;
  name: string;
  boundary_geojson: Record<string, unknown> | null;
  area_sq_km: number | null;
  metadata: Record<string, unknown> | null;
}

export interface SpatialLayer {
  id: string;
  project_id: string;
  name: string;
  layer_type: string | null;
  geojson: Record<string, unknown>;
  style: Record<string, unknown> | null;
  visible: boolean;
  order: number | null;
}

export interface DrillHole {
  id: string;
  project_id: string;
  name: string;
  collar_longitude: number | null;
  collar_latitude: number | null;
  collar_elevation_m: number | null;
  total_depth_m: number | null;
  azimuth_degrees: number | null;
  dip_degrees: number | null;
  metadata: Record<string, unknown> | null;
  sample_count: number;
}

export interface Sample {
  id: string;
  drill_hole_id: string;
  depth_from_m: number | null;
  depth_to_m: number | null;
  grade_mn_percent: number | null;
  grade_fe_percent: number | null;
  grade_sio2_percent: number | null;
  grade_al2o3_percent: number | null;
  sample_type: string | null;
  metadata: Record<string, unknown> | null;
}

export interface Memory {
  id: string;
  project_id: string;
  memory_type: "objective" | "finding" | "assumption" | "decision" | "risk" | "issue" | "scenario" | "geological_observation";
  key: string;
  value: string | null;
  source: string | null;
  agent_type: string | null;
  created_at: string;
  relevance_score?: number | null;
}

export interface ProductionScenario {
  id: string;
  project_id: string;
  name: string;
  description: string | null;
  parameters: Record<string, number | string | null>;
  results: Record<string, number | string | null> | null;
  status: string;
  created_at: string;
}

export interface ProductionScenarioInput {
  name: string;
  ore_resource_tonnes: number;
  nominal_capacity_t_per_year: number;
  availability_percent: number;
  utilization_percent: number;
  ore_grade_mn_percent: number;
  recovery_percent: number;
}

export interface ProductionScenarioResult {
  name: string;
  effective_capacity_t_per_year: number;
  mine_life_years: number;
  whole_operating_years: number;
  annual_recovered_mn_tonnes_at_steady_state: number;
}

export interface ProductionScheduleYear {
  year: number;
  ore_mined_tonnes: number;
  manganese_recovered_tonnes: number;
  resource_remaining_tonnes: number;
}

export interface ProjectReport {
  id: string;
  project_id: string;
  title: string;
  report_type: string | null;
  content: Record<string, unknown> | null;
  status: string;
  created_at: string;
}

export interface KnowledgeDocument {
  id: string;
  project_id: string;
  name: string;
  file_type: string | null;
  file_size: number | null;
  status: string;
  page_count: number | null;
  chunk_count: number | null;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface KnowledgeCitation {
  document_id: string;
  document_name: string;
  page_number: number | null;
  passage: string;
  chunk_id: string;
  source_metadata: Record<string, unknown>;
  relevance_score: number;
  workflow_task_id?: string | null;
}

export interface ResourceInput {
  area_m2: number;
  thickness_m: number;
  density_t_per_m3: number;
  grade_mn_percent: number;
  recovery_percent: number;
}

export interface ResourceEstimate {
  volume_m3: number;
  ore_tonnes: number;
  contained_mn_tonnes: number;
  recoverable_mn_tonnes: number;
  classification: string;
}

export interface ResourceScenarioEstimate {
  estimate: ResourceEstimate;
}

export interface ReserveAssessment {
  id: string;
  project_id: string;
  methodology: string | null;
  evidence_summary: string | null;
  confidence_score: number | null;
  resource_estimate: { scenarios?: Record<string, ResourceInput>; estimates?: Record<string, ResourceEstimate>; provenance?: { formulas?: string[]; assumptions?: string[]; inputs?: Record<string, unknown>; input_units?: Record<string, string>; output_units?: Record<string, string>; method?: string } } | null;
  assumptions: string[] | Record<string, unknown> | null;
  status: string | null;
  created_at: string;
}

export interface GradeStatistics {
  sample_count: number;
  missing_count: number;
  mean_percent: number;
  median_percent: number;
  population_std_dev_percentage_points: number;
  minimum_percent: number;
  maximum_percent: number;
}

export interface WeightedGrade {
  weighted_average_grade_mn_percent: number;
  included_intervals: number;
  excluded_missing_grade_intervals: number;
  total_included_length_m: number;
}

export interface WorkflowHistory {
  id: string;
  workflow_type: string;
  status: string;
  started_at: string | null;
  completed_at: string | null;
  error: string | null;
}

export type WorkflowStatus = "pending" | "running" | "completed" | "partial" | "failed" | "cancelled" | "waiting_for_approval";
export type WorkflowTaskStatus = "pending" | "ready" | "running" | "completed" | "failed" | "cancelled" | "retrying" | "waiting_for_approval";
export type WorkflowAgentType = "geospatial_analyst" | "reserve_evidence" | "production_planning" | "validation_risk" | "orchestrator";
export interface WorkflowTaskState {
  task_id: string;
  agent_type: WorkflowAgentType;
  status: WorkflowTaskStatus;
  depends_on: string[];
  attempt_count: number;
  input_data: Record<string, unknown> | null;
  output: Record<string, unknown> | null;
  error: string | null;
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number | null;
}
export interface WorkflowRun {
  workflow_id: string;
  name: string;
  status: WorkflowStatus;
  tasks: WorkflowTaskState[];
  result: Record<string, unknown> | null;
  error: string | null;
  started_at: string | null;
  completed_at: string | null;
}
export interface WorkflowTrace {
  logs: Array<{ id: string; task_id: string; agent_type: WorkflowAgentType; level: string; message: string; timestamp: string }>;
  tools: Array<{ id: string; task_id: string; agent_type: WorkflowAgentType; tool_name: string; status: string; duration_ms: number | null; created_at: string; input: unknown; output: unknown }>;
  validations: Array<{ id: string; task_id: string; overall_status: string | null; passed: number | null; failed: number | null; warnings: number | null; checks: unknown }>;
}

export interface ActivityLog {
  id: string;
  task_id: string;
  agent_type: string;
  level: string;
  message: string;
  metadata: Record<string, unknown> | null;
  timestamp: string;
}

export interface ToolHistory {
  id: string;
  task_id: string;
  agent_type: string;
  tool_name: string;
  status: string;
  duration_ms: number | null;
  created_at: string;
}

export interface ProjectObservability {
  project_id: string;
  workflow_executions: number;
  workflow_statuses: Record<string, number>;
  agent_executions: number;
  tool_executions: number;
  validation_checks_passed: number;
  validation_checks_failed: number;
  validation_warnings: number;
  api_errors: number;
  agent_statuses?: Record<string, number>;
  agent_retries?: number;
  agent_duration_ms_total?: number;
  tool_statuses?: Record<string, number>;
  tool_duration_ms_total?: number;
  llm_calls?: number;
  llm_failures?: number;
  llm_duration_ms_total?: number;
  llm_input_tokens?: number | null;
  llm_output_tokens?: number | null;
}

export interface AgentExecutionRecord {
  task_id: string; workflow_id: string; agent_type: string; status: string; duration_ms: number | null;
  attempt_count: number; started_at: string | null; completed_at: string | null; error: string | null;
  input: unknown; output: unknown;
}
export interface ToolExecutionRecord extends ToolHistory {
  input: unknown; output: unknown;
}
export interface ValidationRecord {
  id: string; task_id: string; workflow_id: string; agent_type: string; overall_status: string | null;
  passed: number; failed: number; warnings: number; checks: unknown;
}
export interface ApiErrorRecord { id: string; method: string; path: string; status_code: number; created_at: string | null; }
export interface LLMCallRecord {
  id: string; provider: string; model: string; agent_id: string | null; status: string;
  duration_ms: number; input_tokens: number | null; output_tokens: number | null; created_at: string;
}
export interface RuntimeSettings {
  application: { name: string; environment: string; debug_mode: boolean; database_backend: string; upload_limit_mb: number };
  llm: { provider: string; model: string; api_key_configured: boolean; configuration_source: string };
  security: { account_active: boolean; account_role: string; jwt_algorithm: string; access_token_lifetime_minutes: number };
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
}

export interface HealthResponse {
  status: string;
  database: string;
}
