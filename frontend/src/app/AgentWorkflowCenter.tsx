import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Activity, AlertTriangle, Check, CircleStop, GitBranch, Play, Plus, RefreshCw, ShieldCheck, Trash2, Wifi, WifiOff } from "lucide-react";
import { toast } from "sonner";
import { api } from "../api/client";
import type { WorkflowAgentType, WorkflowRun, WorkflowTaskState } from "../api/types";
import { useAuthStore } from "../stores/authStore";

type Props = { projectId: string; writable: boolean };
type DraftTask = { task_id: string; agent_type: WorkflowAgentType; depends_on: string[]; input_text: string; max_retries: number; requires_approval: boolean };
const agentChoices: Array<{ id: WorkflowAgentType; label: string; hint: string }> = [
  { id: "geospatial_analyst", label: "Geospatial analyst", hint: '{ "request": "...", "boundary_geojson": { ... } }' },
  { id: "reserve_evidence", label: "Reserve evidence", hint: '{ "request": "...", "assay_grades_mn_percent": [ ... ] }' },
  { id: "production_planning", label: "Production planning", hint: '{ "request": "...", "throughput": { ... } }' },
  { id: "validation_risk", label: "Validation and risk", hint: '{ "tool_calls": [ ... ], "known_missing_evidence": [ ... ] }' },
  { id: "orchestrator", label: "Orchestrator", hint: '{ "objective": "...", "reserve": { ... }, "production": { ... } }' },
];
const terminal = (status?: string) => ["completed", "partial", "failed", "cancelled"].includes(status ?? "");
const statusClass = (status: string) => `status-pill ${status === "completed" ? "status-active" : status === "failed" || status === "partial" ? "status-failed" : ""}`;
const pretty = (value: unknown) => JSON.stringify(value, null, 2) ?? "—";
const agentName = (agent: string) => agentChoices.find((item) => item.id === agent)?.label ?? agent.replaceAll("_", " ");
function initialInput(agent: WorkflowAgentType) {
  if (agent === "geospatial_analyst") return JSON.stringify({ request: "Review the supplied project spatial evidence." }, null, 2);
  if (agent === "reserve_evidence") return JSON.stringify({ request: "Review the supplied project geological evidence." }, null, 2);
  if (agent === "production_planning") return JSON.stringify({ request: "Review the supplied production assumptions." }, null, 2);
  if (agent === "orchestrator") return JSON.stringify({ objective: "Coordinate a project evidence review." }, null, 2);
  return JSON.stringify({ known_missing_evidence: [] }, null, 2);
}

function freshTask(index: number, dependsOn: string[] = []): DraftTask {
  const agent_type: WorkflowAgentType = index === 0 ? "reserve_evidence" : "validation_risk";
  return { task_id: `task_${index + 1}`, agent_type, depends_on: dependsOn, input_text: initialInput(agent_type), max_retries: 1, requires_approval: false };
}

export function AgentWorkflowCenter({ projectId, writable }: Props) {
  const qc = useQueryClient();
  const token = useAuthStore((state) => state.token);
  const [activeId, setActiveId] = useState("");
  const [showBuilder, setShowBuilder] = useState(false);
  const [name, setName] = useState("Project evidence review");
  const [concurrency, setConcurrency] = useState("4");
  const [tasks, setTasks] = useState<DraftTask[]>([freshTask(0)]);
  const [inputError, setInputError] = useState("");
  const [live, setLive] = useState(false);
  const runs = useQuery({ queryKey: ["project", projectId, "workflow-runs"], queryFn: () => api.workflowRuns(projectId), refetchInterval: 5000 });
  const active = (runs.data?.workflows ?? []).find((run) => run.workflow_id === activeId) ?? runs.data?.workflows?.[0] ?? null;
  const detail = useQuery({ queryKey: ["workflow", active?.workflow_id], queryFn: () => api.workflowRun(active!.workflow_id), enabled: Boolean(active?.workflow_id), refetchInterval: (query) => terminal(query.state.data?.status) ? false : 3000 });
  const trace = useQuery({ queryKey: ["workflow", active?.workflow_id, "trace"], queryFn: () => api.workflowTrace(active!.workflow_id), enabled: Boolean(active?.workflow_id), refetchInterval: () => terminal(detail.data?.status) ? false : 4000 });
  const state = detail.data ?? active;
  const running = Boolean(state && !terminal(state.status));
  const create = useMutation({ mutationFn: async () => {
    setInputError("");
    const parallel = Number(concurrency);
    if (!name.trim()) throw new Error("Enter a workflow name.");
    if (!Number.isInteger(parallel) || parallel < 1 || parallel > 32) throw new Error("Concurrency must be a whole number from 1 to 32.");
    const nodes = tasks.map((task) => {
      let input_data: unknown;
      try { input_data = JSON.parse(task.input_text); } catch { throw new Error(`${task.task_id}: inputs must be valid JSON.`); }
      if (!input_data || Array.isArray(input_data) || typeof input_data !== "object") throw new Error(`${task.task_id}: inputs must be a JSON object.`);
      return { task_id: task.task_id.trim(), agent_type: task.agent_type, input_data: input_data as Record<string, unknown>, depends_on: task.depends_on, max_retries: task.max_retries, requires_approval: task.requires_approval };
    });
    return api.createWorkflow(projectId, { name: name.trim(), max_concurrency: parallel, nodes });
  }, onSuccess: (run) => { setActiveId(run.workflow_id); setShowBuilder(false); void qc.invalidateQueries({ queryKey: ["project", projectId, "workflow-runs"] }); void qc.setQueryData(["workflow", run.workflow_id], run); toast.success("Workflow started"); }, onError: (error) => setInputError(error.message) });
  const cancel = useMutation({ mutationFn: api.cancelWorkflow, onSuccess: (run) => { void qc.setQueryData(["workflow", run.workflow_id], run); void qc.invalidateQueries({ queryKey: ["project", projectId, "workflow-runs"] }); toast.success("Workflow cancelled"); }, onError: (error) => toast.error(error.message) });
  const approval = useMutation({ mutationFn: ({ workflowId, taskId, approved }: { workflowId: string; taskId: string; approved: boolean }) => api.approveWorkflowTask(workflowId, taskId, approved), onSuccess: (run) => { void qc.setQueryData(["workflow", run.workflow_id], run); void qc.invalidateQueries({ queryKey: ["project", projectId, "workflow-runs"] }); toast.success("Approval response recorded"); }, onError: (error) => toast.error(error.message) });

  useEffect(() => {
    if (!active?.workflow_id || !token) { setLive(false); return; }
    let socket: WebSocket | undefined;
    let retryTimer: ReturnType<typeof setTimeout> | undefined;
    let disposed = false;
    const connect = () => {
      if (disposed) return;
      const base = (import.meta.env.VITE_API_BASE_URL || "/api/v1").replace(/\/$/, "");
      const url = new URL(base, window.location.origin);
      url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
      url.pathname = `${url.pathname.replace(/\/$/, "")}/workflows/${active.workflow_id}/ws`;
      url.searchParams.set("token", token);
      socket = new WebSocket(url);
      socket.onopen = () => setLive(true);
      socket.onclose = () => { setLive(false); if (!disposed) retryTimer = setTimeout(connect, 1800); };
      socket.onerror = () => socket?.close();
      socket.onmessage = (event) => {
        try {
          const message = JSON.parse(event.data) as { state?: WorkflowRun };
          if (message.state) {
            void qc.setQueryData(["workflow", active.workflow_id], message.state);
            void qc.invalidateQueries({ queryKey: ["project", projectId, "workflow-runs"] });
            void qc.invalidateQueries({ queryKey: ["workflow", active.workflow_id, "trace"] });
          }
        } catch { /* polling remains available if an event frame is malformed */ }
      };
    };
    connect();
    return () => { disposed = true; setLive(false); if (retryTimer) clearTimeout(retryTimer); socket?.close(); };
  }, [active?.workflow_id, token, qc, projectId]);

  const progress = useMemo(() => {
    const taskRows = detail.data?.tasks ?? active?.tasks ?? [];
    return taskRows.length ? Math.round(taskRows.filter((task) => ["completed", "failed", "cancelled"].includes(task.status)).length / taskRows.length * 100) : 0;
  }, [detail.data, active]);
  function addTask() { setTasks((current) => { const nextIndex = Math.max(0, ...current.map((task) => Number(task.task_id.match(/\d+$/)?.[0] ?? 0))) + 1; return [...current, freshTask(nextIndex - 1, current.length ? [current[current.length - 1].task_id] : [])].map((task, index) => index === current.length ? { ...task, task_id: `task_${nextIndex}` } : task); }); }
  function updateTask(index: number, changes: Partial<DraftTask>) { setTasks((current) => current.map((task, position) => position === index ? { ...task, ...changes } : task)); }
  function changeAgent(index: number, agent_type: WorkflowAgentType) { updateTask(index, { agent_type, input_text: initialInput(agent_type) }); }
  function removeTask(index: number) { const removed = tasks[index].task_id; setTasks((current) => current.filter((_, i) => i !== index).map((task) => ({ ...task, depends_on: task.depends_on.filter((item) => item !== removed) }))); }

  return <div className="workflow-center">
    <div className="workflow-heading"><div><span className="eyebrow">AGENT WORKFLOW CENTER</span><h2>Orchestrate and inspect runs</h2><p>Launch specialized agents, follow task dependencies, and inspect their real execution traces.</p></div><div className="workflow-heading-actions"><span className={`workflow-live ${live ? "is-live" : ""}`}>{live ? <Wifi size={14} /> : <WifiOff size={14} />}{live ? "Live updates" : "Reconnect enabled"}</span>{writable && <button className="button button-primary" onClick={() => setShowBuilder((value) => !value)}><Plus size={15} /> Start workflow</button>}</div></div>
    <div className="workflow-layout">
      <aside className="content-card workflow-register"><div className="panel-heading"><div><span className="eyebrow">PROJECT RUNS</span><h2>{runs.data?.workflows.length ?? 0} workflows</h2></div><button className="icon-button" aria-label="Refresh workflows" onClick={() => { void runs.refetch(); if (active?.workflow_id) { void detail.refetch(); void trace.refetch(); } }}><RefreshCw size={15} /></button></div>
        {runs.isLoading ? <div className="inline-loading"><span className="spinner" /> Loading workflows…</div> : runs.isError ? <div className="workspace-notice"><AlertTriangle size={16} />{runs.error.message}</div> : runs.data!.workflows.length === 0 ? <div className="register-empty"><Activity size={18} /><strong>No workflow runs</strong><p>Started runs and their history will appear here.</p></div> : <div className="workflow-run-list">{runs.data!.workflows.map((run) => <button key={run.workflow_id} className={`workflow-run-item ${(state?.workflow_id ?? active?.workflow_id) === run.workflow_id ? "selected" : ""}`} onClick={() => setActiveId(run.workflow_id)}><span><strong>{run.name}</strong><small>{run.tasks.length} tasks · {run.started_at ? new Date(run.started_at).toLocaleString() : "Queued"}</small></span><span className={statusClass(run.status)}><i />{run.status.replaceAll("_", " ")}</span></button>)}</div>}
      </aside>

      <main className="workflow-main">
        {showBuilder && writable && <section className="content-card workflow-builder"><div className="panel-heading"><div><span className="eyebrow">WORKFLOW DESIGNER</span><h2>Configure an agent run</h2><p className="panel-subtitle">Define each agent task's structured input and dependency. Inputs must match that agent's schema. Reference a completed dependency with a JSON object such as <code>{'{"$ref":"task_1.output.calculations"}'}</code>.</p></div><button className="icon-button" aria-label="Close workflow designer" onClick={() => setShowBuilder(false)}>×</button></div><div className="workflow-builder-top"><label>Workflow name<input className="workspace-input" maxLength={100} value={name} onChange={(event) => setName(event.target.value)} /></label><label>Parallel tasks<input className="workspace-input" type="number" min="1" max="32" value={concurrency} onChange={(event) => setConcurrency(event.target.value)} /></label></div>
          <div className="workflow-drafts">{tasks.map((task, index) => <article className="workflow-draft" key={task.task_id}><div className="workflow-draft-head"><div><span className="eyebrow">TASK {index + 1}</span><h3>{task.task_id}</h3></div>{tasks.length > 1 && <button className="icon-button destructive-icon" aria-label={`Remove ${task.task_id}`} onClick={() => removeTask(index)}><Trash2 size={15} /></button>}</div><div className="workflow-draft-grid"><label>Agent<select className="workspace-input" value={task.agent_type} onChange={(event) => changeAgent(index, event.target.value as WorkflowAgentType)}>{agentChoices.map((agent) => <option key={agent.id} value={agent.id}>{agent.label}</option>)}</select></label><label>Retries<input className="workspace-input" type="number" min="0" max="5" value={task.max_retries} onChange={(event) => updateTask(index, { max_retries: Number(event.target.value) })} /></label></div><label>Depends on<div className="workflow-dependency-picks">{tasks.slice(0, index).map((parent) => <label key={parent.task_id}><input type="checkbox" checked={task.depends_on.includes(parent.task_id)} onChange={() => updateTask(index, { depends_on: task.depends_on.includes(parent.task_id) ? task.depends_on.filter((id) => id !== parent.task_id) : [...task.depends_on, parent.task_id] })} />{parent.task_id}</label>)}{index === 0 && <small>Root task · no dependencies</small>}</div></label><label>Agent inputs <small>JSON object</small><textarea className="workspace-input workflow-json-input" spellCheck={false} value={task.input_text} onChange={(event) => updateTask(index, { input_text: event.target.value })} /><small className="workflow-schema-hint">Example: {agentChoices.find((agent) => agent.id === task.agent_type)?.hint}</small></label><label className="workflow-approval-toggle"><input type="checkbox" checked={task.requires_approval} onChange={(event) => updateTask(index, { requires_approval: event.target.checked })} />Pause for human approval before this task</label></article>)}</div>
          <div className="workflow-builder-actions"><button className="button button-secondary" onClick={addTask}><Plus size={14} /> Add agent task</button><button className="button button-primary" disabled={create.isPending} onClick={() => create.mutate()}><Play size={14} />{create.isPending ? "Starting…" : "Start workflow"}</button></div>{inputError && <p className="form-error" role="alert">{inputError}</p>}
        </section>}

        {state ? <><section className="content-card workflow-run-detail"><div className="workflow-detail-head"><div><span className="eyebrow">WORKFLOW RUN · {live ? "CONNECTED" : "POLLING"}</span><h2>{state.name}</h2><p>{state.workflow_id} · Started {state.started_at ? new Date(state.started_at).toLocaleString() : "waiting to start"}</p></div><div className="workflow-detail-actions"><span className={statusClass(state.status)}><i />{state.status.replaceAll("_", " ")}</span>{writable && running && <button className="button button-secondary" disabled={cancel.isPending} onClick={() => cancel.mutate(state.workflow_id)}><CircleStop size={14} />Cancel run</button>}</div></div><div className="workflow-progress"><div><span>Task progress</span><strong>{progress}%</strong></div><div className="workflow-progress-track"><i style={{ width: `${progress}%` }} /></div></div>
          <div className="workflow-task-list">{state.tasks.map((task, index) => <WorkflowTask key={task.task_id} task={task} index={index} writable={writable} onApproval={(taskId, approved) => approval.mutate({ workflowId: state.workflow_id, taskId, approved })} approvalPending={approval.isPending} />)}</div>{state.error && <div className="workspace-notice workflow-error"><AlertTriangle size={16} /><span>{state.error}</span></div>}
          {state.result && <details className="workflow-synthesis"><summary><ShieldCheck size={15} /> Final workflow result / synthesis</summary><pre>{pretty(state.result)}</pre></details>}
        </section>
        <section className="content-card workflow-trace"><div className="panel-heading"><div><span className="eyebrow">EXECUTION TRACE</span><h2>Agent activity, tools, and validation</h2></div><span className="workflow-trace-counts">{trace.data?.logs.length ?? 0} events · {trace.data?.tools.length ?? 0} tool calls</span></div>{trace.isLoading ? <div className="inline-loading"><span className="spinner" /> Loading trace…</div> : trace.isError ? <div className="workspace-notice"><AlertTriangle size={16} />{trace.error.message}</div> : <><div className="workflow-event-list">{trace.data!.logs.slice(-30).reverse().map((log) => <div className="workflow-event" key={log.id}><span className={`workflow-event-dot ${log.level}`} /><div><strong>{agentName(log.agent_type)} · {log.task_id}</strong><p>{log.message}</p></div><time>{new Date(log.timestamp).toLocaleTimeString()}</time></div>)}{trace.data!.logs.length === 0 && <p className="muted-copy">Agent activity logs will appear while tasks run.</p>}</div>{trace.data!.tools.length > 0 && <div className="workflow-tool-list"><h3>Deterministic tool calls</h3>{trace.data!.tools.map((tool) => <details className="workflow-tool" key={tool.id}><summary><span><strong>{tool.tool_name}</strong><small>{agentName(tool.agent_type)} · {tool.task_id} · {tool.duration_ms ?? "—"} ms</small></span><span className={statusClass(tool.status)}><i />{tool.status}</span></summary><div className="workflow-tool-io"><div><strong>Inputs</strong><pre>{pretty(tool.input)}</pre></div><div><strong>Outputs</strong><pre>{pretty(tool.output)}</pre></div></div></details>)}</div>}{trace.data!.validations.length > 0 && <div className="workflow-validation-list"><h3>Validation results</h3>{trace.data!.validations.map((item) => <details className="workflow-validation" key={item.id}><summary><strong>{item.task_id}</strong><span className={statusClass(item.overall_status ?? "unknown")}><i />{item.overall_status ?? "unknown"}</span><small>{item.passed ?? 0} passed · {item.failed ?? 0} failed · {item.warnings ?? 0} warnings</small></summary><pre>{pretty(item.checks)}</pre></details>)}</div>}</>}</section>
        </> : <section className="content-card workflow-no-selection"><GitBranch size={22} /><h2>Select a workflow run</h2><p>Open a previous run or start a new workflow to inspect task execution.</p>{writable && <button className="button button-primary" onClick={() => setShowBuilder(true)}><Plus size={14} /> Configure workflow</button>}</section>}
      </main>
    </div>
  </div>;
}

function WorkflowTask({ task, index, writable, onApproval, approvalPending }: { task: WorkflowTaskState; index: number; writable: boolean; onApproval: (taskId: string, approved: boolean) => void; approvalPending: boolean }) {
  return <article className={`workflow-task ${task.status}`}><div className="workflow-task-index">{task.status === "completed" ? <Check size={15} /> : index + 1}</div><div className="workflow-task-body"><div className="workflow-task-heading"><div><strong>{task.task_id}</strong><small>{agentName(task.agent_type)}</small></div><span className={statusClass(task.status)}><i />{task.status.replaceAll("_", " ")}</span></div>{task.depends_on.length > 0 && <div className="workflow-task-deps"><GitBranch size={12} />Depends on {task.depends_on.join(", ")}</div>}<div className="workflow-task-meta"><span>{task.attempt_count} {task.attempt_count === 1 ? "attempt" : "attempts"}</span>{task.duration_ms != null && <span>{task.duration_ms} ms</span>}{task.started_at && <span>Started {new Date(task.started_at).toLocaleTimeString()}</span>}{task.completed_at && <span>Ended {new Date(task.completed_at).toLocaleTimeString()}</span>}</div>{task.error && <p className="workflow-task-error"><AlertTriangle size={13} />{task.error}</p>}{task.status === "waiting_for_approval" && writable && <div className="inline-actions"><button className="button button-primary" disabled={approvalPending} onClick={() => onApproval(task.task_id, true)}><Check size={14} />Approve and continue</button><button className="button button-secondary" disabled={approvalPending} onClick={() => onApproval(task.task_id, false)}>Decline</button></div>}{task.output && <details className="workflow-task-output"><summary>Structured agent output</summary><pre>{pretty(task.output)}</pre></details>}</div></article>;
}
