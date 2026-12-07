import { useAuthStore } from "../stores/authStore";
import type { ActivityLog, AgentExecutionRecord, ApiErrorRecord, Dataset, DrillHole, GradeStatistics, HealthResponse, KnowledgeCitation, KnowledgeDocument, LLMCallRecord, Memory, MiningArea, Project, ProjectObservability, ProjectReport, ProjectSummary, ProductionScenario, ProductionScenarioInput, ProductionScenarioResult, ProductionScheduleYear, ResourceEstimate, ResourceInput, ReserveAssessment, RuntimeSettings, Sample, SpatialLayer, TokenResponse, ToolExecutionRecord, ToolHistory, User, ValidationRecord, WeightedGrade, WorkflowHistory, WorkflowRun, WorkflowTrace } from "./types";

const API_BASE = (import.meta.env.VITE_API_BASE_URL || "/api/v1").replace(/\/$/, "");

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = useAuthStore.getState().token;
  const headers = new Headers(init.headers);
  if (!(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  if (token && !headers.has("Authorization")) headers.set("Authorization", `Bearer ${token}`);

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, { ...init, headers });
  } catch {
    throw new ApiError("Unable to reach the Manganese Intelligence API.", 0);
  }

  if (response.status === 204) return undefined as T;
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const message = getErrorMessage(payload) ?? `Request failed with status ${response.status}.`;
    throw new ApiError(message, response.status);
  }
  return payload as T;
}

async function requestBlob(path: string): Promise<Blob> {
  const headers = new Headers();
  const token = useAuthStore.getState().token;
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let response: Response;
  try { response = await fetch(`${API_BASE}${path}`, { headers }); }
  catch { throw new ApiError("Unable to reach the Manganese Intelligence API.", 0); }
  if (!response.ok) {
    const payload: unknown = await response.json().catch(() => null);
    throw new ApiError(getErrorMessage(payload) ?? `Request failed with status ${response.status}.`, response.status);
  }
  return response.blob();
}

function getErrorMessage(payload: unknown): string | null {
  if (payload && typeof payload === "object" && "detail" in payload) {
    const detail = (payload as { detail?: unknown }).detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail.map((item) => {
        if (item && typeof item === "object" && "msg" in item) {
          return String((item as { msg: unknown }).msg);
        }
        return "Invalid request.";
      }).join(" ");
    }
  }
  return null;
}

export const api = {
  login: ({ email, password }: { email: string; password: string }) =>
    request<TokenResponse>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),
  register: (input: { email: string; password: string; name?: string; full_name?: string }) =>
    request<User>("/auth/register", {
      method: "POST",
      body: JSON.stringify({ name: input.name ?? input.full_name ?? "", email: input.email, password: input.password }),
    }),
  me: (token?: string) => {
    const headers = token ? { Authorization: `Bearer ${token}` } : undefined;
    return request<User>("/auth/me", { headers });
  },
  updateMyProfile: (body: { name: string }) => request<User>("/auth/me", { method: "PATCH", body: JSON.stringify(body) }),
  runtimeSettings: () => request<RuntimeSettings>("/settings/runtime"),
  logout: () => request<{ message: string }>("/auth/logout", { method: "POST" }),
  health: () => request<HealthResponse>("/health"),
  projects: () => request<Project[]>("/projects"),
  createProject: (body: { name: string; description?: string }) => request<Project>("/projects", { method: "POST", body: JSON.stringify(body) }),
  projectSummary: (projectId: string) => request<ProjectSummary>(`/projects/${projectId}/summary`),
  calculateResource: (input: ResourceInput) => request<{ estimate: ResourceEstimate }>("/tools/reserve.resource_estimate/execute", { method: "POST", body: JSON.stringify(input) }),
  calculateGradeStatistics: (grades: Array<number | null>) => request<GradeStatistics>("/tools/reserve.grade_statistics/execute", { method: "POST", body: JSON.stringify({ grades_mn_percent: grades }) }),
  calculateWeightedGrade: (intervals: Array<{ depth_from_m: number; depth_to_m: number; grade_mn_percent: number | null }>) => request<WeightedGrade>("/tools/reserve.weighted_grade/execute", { method: "POST", body: JSON.stringify({ intervals }) }),
  calculateResourceScenarios: (scenarios: Record<string, ResourceInput>) => request<{ estimates: Record<string, ResourceEstimate>; classification: string }>("/tools/reserve.resource_scenarios/execute", { method: "POST", body: JSON.stringify({ scenarios }) }),
  calculateResourceSensitivity: (base: ResourceInput, variation_percent: number) => request<{ base: ResourceEstimate; sensitivities: Record<string, { low: ResourceEstimate; high: ResourceEstimate }>; variation_percent: number }>("/tools/reserve.sensitivity/execute", { method: "POST", body: JSON.stringify({ base, variation_percent }) }),
  reserveAssessments: (projectId: string) => request<ReserveAssessment[]>(`/projects/${projectId}/reserve-assessments`),
  createReserveAssessment: (projectId: string, body: { methodology: string; evidence_summary: string; confidence_score: number; resource_estimate: Record<string, unknown>; assumptions: string[] }) => request<ReserveAssessment>(`/projects/${projectId}/reserve-assessments`, { method: "POST", body: JSON.stringify(body) }),
  deleteReserveAssessment: (assessmentId: string) => request<void>(`/reserve-assessments/${assessmentId}`, { method: "DELETE" }),
  updateProject: (projectId: string, body: Partial<Pick<Project, "name" | "description" | "status">>) => request<Project>(`/projects/${projectId}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteProject: (projectId: string) => request<void>(`/projects/${projectId}`, { method: "DELETE" }),
  datasets: (projectId: string) => request<Dataset[]>(`/projects/${projectId}/datasets`),
  uploadDataset: (projectId: string, file: File, name?: string) => {
    const body = new FormData();
    body.set("file", file);
    if (name?.trim()) body.set("name", name.trim());
    return request<Dataset>(`/projects/${projectId}/datasets`, { method: "POST", body });
  },
  deleteDataset: (datasetId: string) => request<void>(`/datasets/${datasetId}`, { method: "DELETE" }),
  miningAreas: (projectId: string) => request<MiningArea[]>(`/projects/${projectId}/mining-areas`),
  createMiningArea: (projectId: string, body: { name: string; boundary_geojson: Record<string, unknown> }) => request<MiningArea>(`/projects/${projectId}/mining-areas`, { method: "POST", body: JSON.stringify(body) }),
  deleteMiningArea: (areaId: string) => request<void>(`/mining-areas/${areaId}`, { method: "DELETE" }),
  spatialLayers: (projectId: string) => request<SpatialLayer[]>(`/projects/${projectId}/spatial-layers`),
  drillHoles: (projectId: string) => request<DrillHole[]>(`/projects/${projectId}/drill-holes`),
  samples: (holeId: string) => request<Sample[]>(`/drill-holes/${holeId}/samples`),
  normalizedDataset: (datasetId: string) => request<unknown>(`/datasets/${datasetId}/data`),
  geospatialAnalysis: (projectId: string, body: { request: string; boundary_geojson?: Record<string, unknown>; drill_hole_coordinates?: Array<{ longitude: number; latitude: number }>; cluster_radius_m?: number }) => request<Record<string, unknown>>(`/projects/${projectId}/geospatial/analyze`, { method: "POST", body: JSON.stringify(body) }),
  workflows: (projectId: string) => request<{ workflows: WorkflowHistory[] }>(`/projects/${projectId}/observability/workflows`),
  workflowRuns: (projectId: string) => request<{ workflows: WorkflowRun[] }>(`/projects/${projectId}/workflows`),
  workflowRun: (workflowId: string) => request<WorkflowRun>(`/workflows/${workflowId}`),
  workflowTrace: (workflowId: string) => request<WorkflowTrace>(`/workflows/${workflowId}/trace`),
  createWorkflow: (projectId: string, definition: { name: string; max_concurrency: number; nodes: Array<{ task_id: string; agent_type: string; input_data: Record<string, unknown>; depends_on: string[]; max_retries: number; requires_approval: boolean }> }) => request<WorkflowRun>(`/projects/${projectId}/workflows`, { method: "POST", body: JSON.stringify({ definition }) }),
  cancelWorkflow: (workflowId: string) => request<WorkflowRun>(`/workflows/${workflowId}/cancel`, { method: "POST" }),
  approveWorkflowTask: (workflowId: string, taskId: string, approved: boolean, comment?: string) => request<WorkflowRun>(`/workflows/${workflowId}/tasks/${taskId}/approval`, { method: "POST", body: JSON.stringify({ approved, comment }) }),
  activity: (projectId: string) => request<{ logs: ActivityLog[] }>(`/projects/${projectId}/observability/logs`),
  tools: (projectId: string) => request<{ tools: ToolHistory[] }>(`/projects/${projectId}/observability/tools`),
  projectObservability: (projectId: string) => request<ProjectObservability>(`/projects/${projectId}/observability/summary`),
  projectAgentHistory: (projectId: string) => request<{ agents: AgentExecutionRecord[] }>(`/projects/${projectId}/observability/agents`),
  projectToolExecutions: (projectId: string) => request<{ tools: ToolExecutionRecord[] }>(`/projects/${projectId}/observability/tools`),
  projectExecutionLogs: (projectId: string) => request<{ logs: ActivityLog[] }>(`/projects/${projectId}/observability/logs`),
  projectValidations: (projectId: string) => request<{ validations: ValidationRecord[] }>(`/projects/${projectId}/observability/validations`),
  projectApiErrors: (projectId: string) => request<{ api_errors: ApiErrorRecord[] }>(`/projects/${projectId}/observability/api-errors`),
  projectLlmCalls: (projectId: string) => request<{ llm_calls: LLMCallRecord[] }>(`/projects/${projectId}/observability/llm-calls`),
  knowledgeDocuments: (projectId: string) => request<KnowledgeDocument[]>(`/projects/${projectId}/knowledge/documents`),
  uploadKnowledgeDocument: (projectId: string, file: File, name?: string) => {
    const body = new FormData(); body.set("file", file); if (name?.trim()) body.set("name", name.trim());
    return request<KnowledgeDocument>(`/projects/${projectId}/knowledge/documents`, { method: "POST", body });
  },
  deleteKnowledgeDocument: (documentId: string) => request<void>(`/knowledge/documents/${documentId}`, { method: "DELETE" }),
  downloadKnowledgeDocument: (documentId: string) => requestBlob(`/knowledge/documents/${documentId}/original`),
  searchKnowledge: (projectId: string, query: string, limit = 8) => request<{ project_id: string; query: string; retrieval_method: string; citations: KnowledgeCitation[] }>(`/projects/${projectId}/knowledge/search`, { method: "POST", body: JSON.stringify({ query, limit }) }),
  productionScenarios: (projectId: string) => request<ProductionScenario[]>(`/projects/${projectId}/production/scenarios`),
  createProductionScenario: (projectId: string, body: ProductionScenarioInput & { description?: string }) => request<ProductionScenario>(`/projects/${projectId}/production/scenarios`, { method: "POST", body: JSON.stringify(body) }),
  calculateProductionScenario: (scenarioId: string) => request<ProductionScenario>(`/production/scenarios/${scenarioId}/calculate`, { method: "POST" }),
  updateProductionScenario: (scenarioId: string, body: Partial<ProductionScenarioInput & { description: string }>) => request<ProductionScenario>(`/production/scenarios/${scenarioId}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteProductionScenario: (scenarioId: string) => request<void>(`/production/scenarios/${scenarioId}`, { method: "DELETE" }),
  compareProductionScenarios: (projectId: string, scenarios: ProductionScenarioInput[]) => request<{ results: { scenarios: ProductionScenarioResult[] }; provenance: { formulas: string[]; assumptions: string[] } }>(`/projects/${projectId}/production/scenarios/compare`, { method: "POST", body: JSON.stringify({ scenarios }) }),
  productionSensitivity: (input: { ore_resource_tonnes: number; nominal_capacity_t_per_year: number; availability_percent: number; utilization_percent: number; variation_percent: number }) => request<{ base_mine_life_years: number; sensitivity_by_parameter: Record<string, { low: number | null; high: number | null }>; variation_percent: number }>("/tools/production.sensitivity/execute", { method: "POST", body: JSON.stringify(input) }),
  productionSchedule: (input: ProductionScenarioInput & { ramp_up_percent_by_year?: number[]; maximum_years?: number }) => request<{ schedule: ProductionScheduleYear[]; total_ore_mined_tonnes: number; total_manganese_recovered_tonnes: number; mine_life_years: number; depleted: boolean }>("/tools/production.schedule/execute", { method: "POST", body: JSON.stringify(input) }),
  reports: (projectId: string) => request<ProjectReport[]>(`/projects/${projectId}/reports`),
  generateReport: (projectId: string, title?: string) => request<ProjectReport>(`/projects/${projectId}/reports`, { method: "POST", body: JSON.stringify({ title: title?.trim() || undefined }) }),
  report: (reportId: string) => request<ProjectReport>(`/reports/${reportId}`),
  downloadReportPdf: (reportId: string) => requestBlob(`/reports/${reportId}/pdf`),
  deleteReport: (reportId: string) => request<void>(`/reports/${reportId}`, { method: "DELETE"}),
  memories: (projectId: string) => request<Memory[]>(`/projects/${projectId}/memories`),
  createMemory: (projectId: string, body: Pick<Memory, "memory_type" | "key" | "value" | "source" | "agent_type">) => request<Memory>(`/projects/${projectId}/memories`, { method: "POST", body: JSON.stringify(body) }),
  updateMemory: (memoryId: string, body: Partial<Pick<Memory, "memory_type" | "key" | "value" | "source" | "agent_type">>) => request<Memory>(`/memories/${memoryId}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteMemory: (memoryId: string) => request<void>(`/memories/${memoryId}`, { method: "DELETE" }),
};
