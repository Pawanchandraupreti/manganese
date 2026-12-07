import { useEffect, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { Link, Navigate, NavLink, Outlet, Route, Routes, useNavigate } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ArrowUpRight, BarChart3, CheckCircle2, ChevronDown, CircleHelp, FolderKanban, Globe2, Layers3, LogOut, Menu, Moon, Mountain, Settings2, ShieldCheck, Sun, X } from "lucide-react";
import { toast, Toaster } from "sonner";
import { api } from "../api/client";
import { useAuthStore } from "../stores/authStore";
import { DashboardPage, ProjectWorkspacePage, ProjectsIndexPage } from "./ProjectWorkspace";

function Loading({ label = "Loading workspace" }: { label?: string }) {
  return <div className="loading-screen"><span className="spinner" /><span>{label}</span></div>;
}

function SessionGate() {
  const { token, ready, setReady, setUser, clearSession } = useAuthStore();
  useEffect(() => {
    let alive = true;
    if (!token) { setReady(true); return () => { alive = false; }; }
    api.me().then((user) => { if (alive) setUser(user); }).catch(() => { if (alive) clearSession(); }).finally(() => { if (alive) setReady(true); });
    return () => { alive = false; };
  }, [token, setReady, setUser, clearSession]);
  if (!ready) return <Loading />;
  return <Routes>
    <Route path="/login" element={token ? <Navigate to="/app" replace /> : <AuthPage mode="login" />} />
    <Route path="/register" element={token ? <Navigate to="/app" replace /> : <AuthPage mode="register" />} />
    <Route path="/app" element={token ? <AppShell /> : <Navigate to="/login" replace />}>
      <Route index element={<DashboardPage />} />
      <Route path="projects" element={<ProjectsIndexPage />} />
      <Route path="projects/:projectId/*" element={<ProjectWorkspacePage />} />
      <Route path="settings" element={<SettingsPage />} />
    </Route>
    <Route path="*" element={<Navigate to={token ? "/app" : "/login"} replace />} />
  </Routes>;
}

export function App() {
  const theme = useAuthStore((s) => s.theme);
  useEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);
  return <><SessionGate /><Toaster position="bottom-right" theme={theme} richColors /></>;
}

function AuthPage({ mode }: { mode: "login" | "register" }) {
  const isRegister = mode === "register";
  const navigate = useNavigate();
  const setSession = useAuthStore((s) => s.setSession);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault(); setError(""); setBusy(true);
    const form = new FormData(event.currentTarget);
    const email = String(form.get("email") ?? "").trim();
    const password = String(form.get("password") ?? "");
    try {
      if (isRegister) await api.register({ email, password, name: String(form.get("name") ?? "").trim() || "Mineral Intelligence User" });
      const token = await api.login({ email, password });
      const user = await api.me(token.access_token);
      setSession(token.access_token, user);
      toast.success(isRegister ? "Your account is ready" : "Welcome back");
      navigate("/app", { replace: true });
    } catch (e) { setError(e instanceof Error ? e.message : "Unable to sign in. Please try again."); }
    finally { setBusy(false); }
  }
  return <main className="auth-layout">
    <section className="auth-story"><div className="brand"><span className="brand-mark"><Mountain size={20} /></span><span>Manganese<span className="brand-light"> Intelligence</span></span></div>
      <div className="story-copy"><span className="eyebrow">MINERAL INTELLIGENCE PLATFORM</span><h1>See the ground.<br /><em>Understand the market.</em></h1><p>One workspace for mineral supply, assets, and the signals shaping the manganese industry.</p>
        <div className="story-stats"><div><strong>01</strong><span>Assets</span></div><i /><div><strong>02</strong><span>Markets</span></div><i /><div><strong>03</strong><span>Decisions</span></div></div>
      </div><div className="auth-foot"><Globe2 size={15} /> Built for a connected mineral supply chain <span>© 2026 Manganese Intelligence</span></div>
    </section>
    <section className="auth-panel"><div className="auth-card"><div className="mobile-brand brand"><span className="brand-mark"><Mountain size={20} /></span><span>Manganese<span className="brand-light"> Intelligence</span></span></div>
      <span className="eyebrow">{isRegister ? "GET STARTED" : "SECURE WORKSPACE"}</span><h2>{isRegister ? "Create your account" : "Welcome back"}</h2><p className="muted">{isRegister ? "Set up your workspace access in a moment." : "Sign in to continue to your intelligence workspace."}</p>
      <form onSubmit={submit} className="form-stack">
        {isRegister && <label>Full name <input name="name" autoComplete="name" placeholder="Your name" /></label>}
        <label>Email address<input name="email" type="email" autoComplete="email" placeholder="you@company.com" required /></label>
        <label>Password<input name="password" type="password" autoComplete={isRegister ? "new-password" : "current-password"} placeholder="At least 8 characters" minLength={8} required /></label>
        {error && <div className="form-error" role="alert">{error}</div>}
        <button className="button button-primary button-wide" disabled={busy}>{busy ? <><span className="spinner spinner-small" /> {isRegister ? "Creating account…" : "Signing in…"}</> : isRegister ? "Create account" : "Sign in"}<ArrowUpRight size={17} /></button>
      </form><div className="auth-switch">{isRegister ? "Already have access?" : "New to Manganese Intelligence?"} <Link to={isRegister ? "/login" : "/register"}>{isRegister ? "Sign in" : "Create an account"}</Link></div>
      <div className="secure-note"><ShieldCheck size={16} /> Your workspace connection is encrypted</div>
    </div></section>
  </main>;
}

function AppShell() {
  const [drawer, setDrawer] = useState(false);
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, retry: false });
  const user = useAuthStore((s) => s.user);
  const clearSession = useAuthStore((s) => s.clearSession);
  const navigate = useNavigate();
  async function signOut() { try { await api.logout(); } catch { /* local session still needs clearing */ } clearSession(); navigate("/login", { replace: true }); toast.success("Signed out"); }
  const nav = <><div className="nav-label">WORKSPACE</div><NavLink onClick={() => setDrawer(false)} to="/app" end className="nav-link"><BarChart3 size={17} /> Overview</NavLink><NavLink onClick={() => setDrawer(false)} to="/app/projects" className="nav-link"><FolderKanban size={17} /> Projects</NavLink><div className="nav-label nav-label-spaced">PREFERENCES</div><NavLink onClick={() => setDrawer(false)} to="/app/settings" className="nav-link"><Settings2 size={17} /> Settings</NavLink></>;
  return <div className="app-frame">
    <aside className="sidebar"><Link to="/app" className="brand"><span className="brand-mark"><Mountain size={20} /></span><span>Manganese<span className="brand-light"> Intelligence</span></span></Link><div className="workspace-picker"><span className="workspace-icon"><Layers3 size={16} /></span><span><small>WORKSPACE</small><strong>Mineral Intelligence</strong></span><ChevronDown size={15} /></div><nav className="side-nav">{nav}</nav><div className="sidebar-bottom"><div className="sidebar-help"><span className="help-icon"><CircleHelp size={17} /></span><span><strong>Need a hand?</strong><small>Explore workspace help</small></span><ArrowUpRight size={14} /></div><button className="profile-button" onClick={signOut}><span className="avatar">{(user?.name || user?.email || "U").slice(0, 1).toUpperCase()}</span><span className="profile-copy"><strong>{user?.name || "Workspace user"}</strong><small>{user?.email || "Signed in"}</small></span><LogOut size={16} /></button></div></aside>
    {drawer && <div className="mobile-scrim" onClick={() => setDrawer(false)}><aside className="mobile-drawer" onClick={(e) => e.stopPropagation()}><button className="icon-button drawer-close" onClick={() => setDrawer(false)} aria-label="Close navigation"><X size={20} /></button><Link to="/app" className="brand"><span className="brand-mark"><Mountain size={20} /></span><span>Manganese<span className="brand-light"> Intelligence</span></span></Link><nav className="side-nav">{nav}</nav></aside></div>}
    <main className="main-area"><header className="topbar"><button className="icon-button mobile-menu" aria-label="Open navigation" onClick={() => setDrawer(true)}><Menu size={20} /></button><div className="breadcrumbs"><span>Workspace</span><span className="crumb-divider">/</span><strong>Intelligence</strong></div><div className="topbar-actions"><span className="system-status"><i className={health.isError ? "status-dot status-dot-off" : ""} /> {health.isLoading ? "Checking systems" : health.isError ? "API unavailable" : "Systems operational"}</span><span className="topbar-divider" /><button className="icon-button" aria-label="Sign out" onClick={signOut}><LogOut size={17} /></button><span className="avatar avatar-small">{(user?.name || user?.email || "U").slice(0, 1).toUpperCase()}</span></div></header><div className="page-content"><Outlet /></div><footer className="app-footer"><span>MANGANESE INTELLIGENCE <b>·</b> WORKSPACE</span><span>Data informed. Grounded in reality.</span></footer></main>
  </div>;
}

function PageHeading({ eyebrow, title, description, action }: { eyebrow: string; title: string; description: string; action?: ReactNode }) { return <div className="page-heading"><div><span className="eyebrow">{eyebrow}</span><h1>{title}</h1><p>{description}</p></div>{action}</div>; }
function SettingsPage() {
  const user = useAuthStore((s) => s.user); const setUser = useAuthStore((s) => s.setUser); const theme = useAuthStore((s) => s.theme); const setTheme = useAuthStore((s) => s.setTheme);
  const [name, setName] = useState(user?.name ?? "");
  useEffect(() => setName(user?.name ?? ""), [user?.name]);
  const runtime = useQuery({ queryKey: ["settings", "runtime"], queryFn: api.runtimeSettings });
  const health = useQuery({ queryKey: ["settings", "health"], queryFn: api.health, refetchInterval: 30000 });
  const updateProfile = useMutation({ mutationFn: () => api.updateMyProfile({ name: name.trim() }), onSuccess: (updated) => { setUser(updated); toast.success("Profile updated"); }, onError: (error) => toast.error(error.message) });
  const config = runtime.data;
  return <><PageHeading eyebrow="PREFERENCES" title="Settings" description="Manage your profile, environment visibility, model provider status, and local preferences." />
    <div className="settings-stage-grid">
      <section className="content-card settings-card"><div className="section-heading"><div><span className="eyebrow">ACCOUNT</span><h2>Profile</h2><p>Edit your display name. Account email and role are managed by the account system.</p></div><span className="quiet-tag"><ShieldCheck size={14} /> Signed in</span></div><form className="settings-profile-form" onSubmit={(event) => { event.preventDefault(); updateProfile.mutate(); }}><div className="settings-row"><span className="avatar">{(user?.name || user?.email || "U").slice(0, 1).toUpperCase()}</span><span><strong>{user?.email}</strong><small>{user?.role ?? "user"} account</small></span></div><label>Display name<input className="workspace-input" required minLength={1} maxLength={255} value={name} onChange={(event) => setName(event.target.value)} /></label><button className="button button-primary" disabled={updateProfile.isPending || name.trim() === user?.name}>{updateProfile.isPending ? "Saving…" : "Save profile"}</button></form></section>
      <section className="content-card settings-card"><div className="section-heading"><div><span className="eyebrow">LLM PROVIDER</span><h2>Configuration status</h2><p>Provider selection is managed by the deployment environment.</p></div><span className="quiet-tag"><ShieldCheck size={14} /> Secret-safe</span></div>{runtime.isLoading ? <div className="inline-loading"><span className="spinner" /> Checking provider…</div> : runtime.isError ? <div className="workspace-notice">{runtime.error.message}</div> : <div className="runtime-setting-list"><SettingRow label="Provider" value={config!.llm.provider} /><SettingRow label="Model" value={config!.llm.model} /><SettingRow label="API key" value={config!.llm.api_key_configured ? "Configured · value hidden" : "Not configured"} status={config!.llm.api_key_configured ? "ok" : "warning"} /><SettingRow label="Configuration source" value={config!.llm.configuration_source} /></div>}</section>
      <section className="content-card settings-card"><div className="section-heading"><div><span className="eyebrow">APPLICATION PREFERENCES</span><h2>Appearance</h2><p>Theme is saved in this browser and applies across the workspace.</p></div></div><div className="theme-options"><button className={`theme-option ${theme === "light" ? "selected" : ""}`} onClick={() => setTheme("light")}><Sun size={18} /><span><strong>Light</strong><small>Clear and bright</small></span>{theme === "light" && <i />}</button><button className={`theme-option ${theme === "dark" ? "selected" : ""}`} onClick={() => setTheme("dark")}><Moon size={18} /><span><strong>Dark</strong><small>Easy on the eyes</small></span>{theme === "dark" && <i />}</button></div><div className="settings-divider" /><div className="settings-project-link"><span><strong>Project configuration</strong><small>Manage name, description, and status in each project's Settings section.</small></span><Link className="button button-secondary" to="/app/projects">Open projects</Link></div></section>
      <section className="content-card settings-card"><div className="section-heading"><div><span className="eyebrow">SECURITY</span><h2>Account and session</h2><p>Session policy is set by the server environment.</p></div><span className="quiet-tag"><CheckCircle2 size={14} /> Authenticated</span></div>{runtime.isLoading ? <div className="inline-loading"><span className="spinner" /> Loading security settings…</div> : runtime.isError ? <div className="workspace-notice">{runtime.error.message}</div> : <div className="runtime-setting-list"><SettingRow label="Account status" value={config!.security.account_active ? "Active" : "Inactive"} status={config!.security.account_active ? "ok" : "warning"} /><SettingRow label="Account role" value={config!.security.account_role} /><SettingRow label="Token algorithm" value={config!.security.jwt_algorithm} /><SettingRow label="Access-token lifetime" value={`${config!.security.access_token_lifetime_minutes.toLocaleString()} minutes`} /><p className="settings-security-note">Signing out clears this browser's local session. Password changes and token revocation are not available in this workspace.</p></div>}</section>
      <section className="content-card settings-card"><div className="section-heading"><div><span className="eyebrow">ENVIRONMENT STATUS</span><h2>Runtime checks</h2><p>Configuration values are read-only and credentials are never returned.</p></div><span className={`quiet-tag ${health.isError ? "status-failed" : ""}`}><i className={`status-dot ${health.isError ? "status-dot-off" : ""}`} />{health.isLoading ? "Checking" : health.isError ? "Degraded" : "Operational"}</span></div>{runtime.isLoading || health.isLoading ? <div className="inline-loading"><span className="spinner" /> Checking runtime…</div> : runtime.isError ? <div className="workspace-notice">{runtime.error.message}</div> : <div className="runtime-setting-list"><SettingRow label="Application" value={config!.application.name} /><SettingRow label="Environment" value={config!.application.environment} /><SettingRow label="Debug mode" value={config!.application.debug_mode ? "Enabled" : "Disabled"} status={config!.application.debug_mode ? "warning" : "ok"} /><SettingRow label="Database engine" value={config!.application.database_backend} status={health.isError ? "warning" : "ok"} /><SettingRow label="Database health" value={health.isError ? "Unavailable" : health.data?.database ?? "Unknown"} status={health.isError ? "warning" : "ok"} /><SettingRow label="Document upload limit" value={`${config!.application.upload_limit_mb} MB`} /></div>}</section>
    </div>
  </>;
}

function SettingRow({ label, value, status }: { label: string; value: string; status?: "ok" | "warning" }) { return <div className="runtime-setting-row"><span>{label}</span><strong className={status === "warning" ? "runtime-warning" : ""}>{status === "ok" && <CheckCircle2 size={13} />}{value}</strong></div>; }
