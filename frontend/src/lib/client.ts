/*
 * DevAtlas API client.
 *
 * Auth is cookie-based (HttpOnly dv_* cookies) + CSRF double-submit:
 * - GET /api/v1/auth/csrf first (or reuse the cached token),
 * - every mutation sends X-CSRF-Token equal to the dv_csrf cookie.
 * fetch sends the cookies (credentials: "include") and the browser
 * sends the Origin header automatically.
 *
 * In dev, VITE_API_URL is unset and requests go to the same origin,
 * where Vite proxies /api to the FastAPI backend on :8016. In
 * production VITE_API_URL points at the Render backend.
 */
const API_BASE = import.meta.env.VITE_API_URL ?? "";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

let csrfToken: string | null = null;

async function getCsrfToken(): Promise<string> {
  if (csrfToken) return csrfToken;
  const res = await fetch(`${API_BASE}/api/v1/auth/csrf`, {
    credentials: "include",
  });
  if (!res.ok) throw new ApiError(res.status, "Could not reach the server");
  const data = await res.json();
  csrfToken = data.csrf_token as string;
  return csrfToken;
}

export interface ApiOptions {
  method?: string;
  body?: unknown;
}

export async function api<T>(path: string, opts: ApiOptions = {}): Promise<T> {
  const method = opts.method ?? "GET";
  const doFetch = async (): Promise<Response> => {
    const headers: Record<string, string> = {
      "Content-Type": "application/json",
    };
    if (method !== "GET") {
      headers["X-CSRF-Token"] = await getCsrfToken();
    }
    return fetch(`${API_BASE}${path}`, {
      method,
      headers,
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      credentials: "include",
    });
  };

  let res = await doFetch();
  if (res.status === 403 && method !== "GET") {
    // The CSRF cookie may have rotated (e.g. a fresh login in another
    // tab). Fetch a fresh token once and retry.
    const data = await res.json().catch(() => null);
    if (data && data.detail === "csrf_check_failed") {
      csrfToken = null;
      res = await doFetch();
    }
  }
  if (!res.ok) {
    const data = await res.json().catch(() => null);
    const detail =
      data && typeof data.detail === "string"
        ? data.detail
        : `Request failed (${res.status})`;
    throw new ApiError(res.status, detail);
  }
  if (res.status === 204) return undefined as T;
  const data = (await res.json()) as T;
  // Login / verify-email rotate the CSRF token and return the new one
  // in the body. Learn it, or the next mutation would send the stale
  // cached token against the new cookie and get a 403.
  if (
    data &&
    typeof data === "object" &&
    "csrf_token" in data &&
    typeof (data as { csrf_token: unknown }).csrf_token === "string" &&
    (data as { csrf_token: string }).csrf_token
  ) {
    csrfToken = (data as { csrf_token: string }).csrf_token;
  }
  return data;
}

/* ------------------------------------------------------------------ */
/* Types                                                               */
/* ------------------------------------------------------------------ */

export interface User {
  email: string;
  totp_enabled: boolean;
  email_verified: boolean;
}

export interface AuthOut {
  email: string;
  csrf_token: string | null;
}

export interface LoginResult {
  email?: string;
  csrf_token?: string | null;
  totp_required?: boolean;
  pre_token?: string;
}

export type ProjectType =
  | "website"
  | "api"
  | "desktop"
  | "local"
  | "service"
  | "automation"
  | "other";
export type ProjectTier = "free" | "paid" | "trial";

export interface Project {
  id: number;
  name: string;
  slug: string;
  description: string;
  type: ProjectType;
  live_url: string | null;
  health_url: string | null;
  repo_url: string | null;
  // Batch 6 quick links (detail page). Null = not configured;
  // the UI omits the link rather than rendering a dead button.
  host_dashboard_url: string | null;
  logs_url: string | null;
  db_console_url: string | null;
  host: string | null;
  check_interval_minutes: number;
  tier: ProjectTier;
  verified: boolean;
  verified_note: string | null;
  archived: boolean;
  // Round 5: runs only on the owner's laptop — never polled, never
  // "down". Server-determined, like `verified`.
  local_only: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface ProjectInput {
  name: string;
  description?: string;
  type?: ProjectType;
  live_url?: string | null;
  health_url?: string | null;
  repo_url?: string | null;
  host_dashboard_url?: string | null;
  logs_url?: string | null;
  db_console_url?: string | null;
  host?: string | null;
  check_interval_minutes?: number;
  tier?: ProjectTier;
}

/* ------------------------------------------------------------------ */
/* Status engine types (Batch 2 data, Batch 3 display)                 */
/* ------------------------------------------------------------------ */

export type CheckResult =
  | "up"
  | "slow"
  | "down"
  | "cold-start"
  | "not_checked";

export interface CheckRow {
  id: number;
  project_id: number;
  status_code: number | null;
  response_ms: number | null;
  result: CheckResult;
  note: string | null;
  checked_at: string | null;
}

export interface ProjectUptime {
  project_id: number;
  hours: number;
  checks: number;
  up: number;
  down: number;
  uptime_pct: number | null;
}

export interface LocalInfo {
  agent_id: number;
  agent_name: string;
  agent_last_seen_at: string | null;
  agent_stale: boolean;
  stale_after_s: number;
  service_id: number;
  service_slug: string;
  service_name: string;
  kind: "http" | "tcp";
  target: string;
  enabled: boolean;
}

export interface ProjectStatus {
  project: Project;
  latest_check: CheckRow | null;
  uptime_24h: ProjectUptime;
  consecutive_failures: number;
  check_url: string | null;
  /* Batch 7: present when a local agent monitors this project. */
  local: LocalInfo | null;
  /* Batch 8: flap-damping confirmed group ("ok" | "slow" |
   * "down"), null when damping is off or nothing is confirmed
   * yet — the badge then follows the latest check. */
  confirmed_group: "ok" | "slow" | "down" | null;
}

export interface OverviewSummary {
  total: number;
  live: number;
  warning: number;
  down: number;
  unverified: number;
  // Round 5: "unverified" now means only "has a URL, never checked".
  // No URL at all -> no_live_url; laptop-only -> local_only.
  no_live_url: number;
  local_only: number;
  // Batch 7: agent-monitored, but the agent has gone silent —
  // the laptop is off, so these read grey, never down.
  laptop_off: number;
}

export interface UptimeDay {
  date: string; // YYYY-MM-DD (UTC)
  up: number;
  down: number;
  checks: number;
  /* up = all checks answered that day; partial = some down;
   * down = every check failed; none = no checks that day (never
   * rendered as green — an honest gap, not fake uptime). */
  status: "up" | "partial" | "down" | "none";
}

export interface OverviewData {
  projects: ProjectStatus[];
  summary: OverviewSummary;
  // Round 5: the poller's slow threshold (ms), so the UI can show
  // the definition ("Slow > 2 s") instead of hiding it.
  slow_threshold_ms: number;
}

/* ------------------------------------------------------------------ */
/* Auth endpoints                                                      */
/* ------------------------------------------------------------------ */

export const authApi = {
  me: () => api<User>("/api/v1/auth/me"),
  login: (email: string, password: string) =>
    api<LoginResult>("/api/v1/auth/login", {
      method: "POST",
      body: { email, password },
    }),
  verifyTotp: (pre_token: string, code: string) =>
    api<AuthOut>("/api/v1/auth/2fa/verify", {
      method: "POST",
      body: { pre_token, code },
    }),
  register: (email: string, password: string) =>
    api<{ email: string; verification_required: boolean; message: string }>(
      "/api/v1/auth/register",
      { method: "POST", body: { email, password } },
    ),
  verifyEmail: (email: string, code: string) =>
    api<AuthOut>("/api/v1/auth/verify-email", {
      method: "POST",
      body: { email, code },
    }),
  resendCode: (email: string) =>
    api<{ ok: boolean; message: string }>("/api/v1/auth/resend-code", {
      method: "POST",
      body: { email },
    }),
  forgotPassword: (email: string) =>
    api<{ ok: boolean; message: string }>("/api/v1/auth/forgot-password", {
      method: "POST",
      body: { email },
    }),
  resetPassword: (token: string, new_password: string) =>
    api<{ ok: boolean; message: string }>("/api/v1/auth/reset-password", {
      method: "POST",
      body: { token, new_password },
    }),
  changePassword: (current_password: string, new_password: string) =>
    api<{ ok: boolean; message: string }>("/api/v1/auth/change-password", {
      method: "POST",
      body: { current_password, new_password },
    }),
  logout: () => api<{ ok: boolean }>("/api/v1/auth/logout", { method: "POST" }),
  logoutAll: () =>
    api<{ ok: boolean }>("/api/v1/auth/logout-all", { method: "POST" }),
  totpStatus: () =>
    api<{ totp_enabled: boolean }>("/api/v1/auth/2fa/status"),
  totpSetup: (password: string) =>
    api<{ provisioning_uri: string; secret: string }>(
      "/api/v1/auth/2fa/setup",
      { method: "POST", body: { password } },
    ),
  totpEnable: (code: string) =>
    api<{ ok: boolean; backup_codes: string[] }>("/api/v1/auth/2fa/enable", {
      method: "POST",
      body: { code },
    }),
  totpDisable: (password: string) =>
    api<{ ok: boolean }>("/api/v1/auth/2fa/disable", {
      method: "POST",
      body: { password },
    }),
  totpRegenerateCodes: (password: string) =>
    api<{ ok: boolean; backup_codes: string[] }>(
      "/api/v1/auth/2fa/backup-codes",
      { method: "POST", body: { password } },
    ),
};

/* ------------------------------------------------------------------ */
/* Project endpoints                                                   */
/* ------------------------------------------------------------------ */

/* Round 6: the Analytics trend chart fetches check rows inside a
 * window. `since` is an ISO 8601 timestamp; the backend filters
 * checked_at >= since and 422s on an unparseable value. */
function buildChecksUrl(id: number, limit: number, since?: string): string {
  const params = new URLSearchParams({ limit: String(limit) });
  if (since) params.set("since", since);
  return `/api/v1/projects/${id}/checks?${params.toString()}`;
}

export const projectsApi = {
  list: (includeArchived = false) =>
    api<Project[]>(
      `/api/v1/projects${includeArchived ? "?include_archived=true" : ""}`,
    ),
  get: (id: number) => api<Project>(`/api/v1/projects/${id}`),
  create: (input: ProjectInput) =>
    api<Project>("/api/v1/projects", { method: "POST", body: input }),
  update: (id: number, input: Partial<ProjectInput>) =>
    api<Project>(`/api/v1/projects/${id}`, { method: "PATCH", body: input }),
  archive: (id: number) =>
    api<Project>(`/api/v1/projects/${id}/archive`, { method: "POST" }),
  unarchive: (id: number) =>
    api<Project>(`/api/v1/projects/${id}/unarchive`, { method: "POST" }),
  overview: () => api<OverviewData>("/api/v1/projects/overview"),
  uptimeDays: (id: number, days = 90) =>
    api<UptimeDay[]>(`/api/v1/projects/${id}/uptime-days?days=${days}`),
  status: (id: number) =>
    api<ProjectStatus>(`/api/v1/projects/${id}/status`),
  checks: (id: number, limit = 5, since?: string) =>
    api<CheckRow[]>(buildChecksUrl(id, limit, since)),
  checkNow: (id: number) =>
    api<{ ok: boolean; detail?: string; check: CheckRow | null }>(
      `/api/v1/projects/${id}/check-now`,
      { method: "POST" },
    ),
  uptime: (id: number, hours: number) =>
    api<ProjectUptime>(`/api/v1/projects/${id}/uptime?hours=${hours}`),
  checksSeries: (id: number, range: SeriesRange) =>
    api<CheckSeries>(`/api/v1/projects/${id}/checks?range=${range}`),
  deploys: (id: number, limit = 10) =>
    api<DeployListOut>(`/api/v1/projects/${id}/deploys?limit=${limit}`),
  commits: (id: number, limit = 5) =>
    api<CommitListOut>(`/api/v1/projects/${id}/commits?limit=${limit}`),
};

/* ------------------------------------------------------------------ */
/* Incidents (Batch 4)                                                 */
/* ------------------------------------------------------------------ */

export type IncidentKind = "down" | "slow";
export type IncidentStatus = "open" | "acknowledged" | "resolved";
export type IncidentResolution = "recovered" | "manual" | null;

export interface IncidentRow {
  id: number;
  project_id: number;
  project_name: string;
  project_slug: string;
  kind: IncidentKind;
  status: IncidentStatus;
  started_at: string;
  ended_at: string | null;
  /** Live seconds for active incidents; stored duration once resolved. */
  duration_s: number | null;
  acknowledged_at: string | null;
  resolution: IncidentResolution;
  escalated_at: string | null;
  summary: string | null;
  /** The project's latest check result right now (context, not state). */
  project_current_result: CheckResult | null;
}

export interface IncidentDetail extends IncidentRow {
  checks: CheckRow[];
}

export interface IncidentSummary {
  open: number;
  acknowledged: number;
  active: number;
  down_now: number;
  resolved_24h: number;
  resolved_7d: number;
  opened_7d: number;
  mttr_7d_s: number | null;
}

export type IncidentStatusFilter =
  | "all"
  | "active"
  | "open"
  | "acknowledged"
  | "resolved";

export const incidentsApi = {
  list: (status: IncidentStatusFilter = "all", limit = 200,
         projectId?: number) =>
    api<{ incidents: IncidentRow[] }>(
      `/api/v1/incidents?status=${status}&limit=${limit}` +
        (projectId !== undefined ? `&project_id=${projectId}` : ""),
    ),
  summary: () => api<IncidentSummary>("/api/v1/incidents/summary"),
  detail: (id: number) => api<IncidentDetail>(`/api/v1/incidents/${id}`),
  acknowledge: (id: number) =>
    api<IncidentRow>(`/api/v1/incidents/${id}/acknowledge`, {
      method: "POST",
    }),
  resolve: (id: number, note?: string) =>
    api<IncidentRow>(`/api/v1/incidents/${id}/resolve`, {
      method: "POST",
      body: note ? { note } : {},
    }),
};

/* ------------------------------------------------------------------ */
/* Integrations (Batch 5)                                              */
/* ------------------------------------------------------------------ */

export interface GithubCommit {
  sha: string;
  message: string;
  author: string | null;
  date: string | null;
  url: string | null;
}

export interface GithubIntegration {
  provider: "github";
  repo: string | null;
  configured: boolean;
  authenticated: boolean;
  last_status: string | null;
  last_error: string | null;
  last_synced_at: string | null;
  data: {
    repo: string;
    html_url: string | null;
    default_branch: string | null;
    pushed_at: string | null;
    open_issues: number | null;
    authenticated: boolean;
    last_commit?: GithubCommit;
    open_prs?: number;
  } | null;
}

export interface DeployRow {
  id: number;
  provider?: string;
  status: "live" | "failed" | "building";
  commit_sha: string | null;
  commit_message: string | null;
  deployed_at: string | null;
  duration_s: number | null;
  // Batch 6: host dashboard (logs) URL, built server-side from
  // real ids; null when it cannot be built honestly.
  logs_url?: string | null;
}

export interface RenderIntegration {
  provider: "render";
  key_configured: boolean;
  service_id: string | null;
  last_status: string | null;
  last_error: string | null;
  last_synced_at: string | null;
  deploys: DeployRow[];
}

export interface IntegrationsOut {
  github: GithubIntegration;
  render: RenderIntegration;
}

export const integrationsApi = {
  get: (projectId: number) =>
    api<IntegrationsOut>(`/api/v1/projects/${projectId}/integrations`),
  syncGithub: (projectId: number) =>
    api<IntegrationsOut>(
      `/api/v1/projects/${projectId}/integrations/github/sync`,
      { method: "POST" },
    ),
  syncRender: (projectId: number) =>
    api<IntegrationsOut>(
      `/api/v1/projects/${projectId}/integrations/render/sync`,
      { method: "POST" },
    ),
  setRenderService: (projectId: number, serviceId: string) =>
    api<IntegrationsOut>(`/api/v1/projects/${projectId}/integrations/render`, {
      method: "PUT",
      body: { service_id: serviceId },
    }),
};

/* ------------------------------------------------------------------ */
/* Batch 6: detail data + activity timeline                            */
/* ------------------------------------------------------------------ */

export type SeriesRange = "24h" | "7d" | "30d";

export interface SeriesRawPoint {
  t: string;
  ms: number | null;
  result: CheckResult;
  status_code: number | null;
}

export interface SeriesBucket {
  t: string;
  avg_ms: number | null;
  p95_ms: number | null;
  up: number;
  slow: number;
  down: number;
  checks: number;
}

export interface CheckSeries {
  project_id: number;
  range: SeriesRange;
  bucketed: boolean;
  slow_threshold_ms: number;
  from: string;
  to: string;
  points: SeriesRawPoint[] | SeriesBucket[];
}

export interface DeployListOut {
  deploys: DeployRow[];
  render: {
    key_configured: boolean;
    service_id: string | null;
    last_status: string | null;
    last_error: string | null;
    last_synced_at: string | null;
  };
  vercel: { connected: boolean };
}

export interface CommitListOut {
  configured: boolean;
  repo: string | null;
  html_url: string | null;
  open_issues: number | null;
  open_prs: number | null;
  last_status: string | null;
  last_error: string | null;
  last_synced_at: string | null;
  commits: GithubCommit[];
}

export type ActivityKind =
  | "incident_opened"
  | "incident_escalated"
  | "incident_resolved"
  | "deploy_live"
  | "deploy_failed"
  | "commit"
  | "status_down"
  | "status_slow"
  | "status_recovered";

export type ActivityFilter =
  | "all"
  | "deploys"
  | "incidents"
  | "commits"
  | "status";

export interface ActivityEventRow {
  id: number;
  kind: ActivityKind;
  project_id: number;
  project_name: string;
  project_slug: string;
  title: string;
  detail: string | null;
  ref_id: number | null;
  occurred_at: string;
}

export interface ActivityOut {
  events: ActivityEventRow[];
  next_cursor: string | null;
}

export const activityApi = {
  list: (kind: ActivityFilter = "all", limit = 50, before?: string) =>
    api<ActivityOut>(
      `/api/v1/activity?kind=${kind}&limit=${limit}` +
        (before ? `&before=${encodeURIComponent(before)}` : ""),
    ),
};

/* ------------------------------------------------------------------ */
/* Local agent (Batch 7)                                               */
/* ------------------------------------------------------------------ */

export interface LocalServiceRow {
  id: number;
  agent_id: number;
  project_id: number;
  name: string;
  slug: string;
  kind: "http" | "tcp";
  host: string;
  port: number;
  path: string;
  expected_status: number | null;
  slow_ms: number;
  enabled: boolean;
}

export interface LocalAgentRow {
  id: number;
  name: string;
  hostname: string | null;
  agent_version: string | null;
  last_seen_at: string | null;
  stale: boolean;
  stale_after_s: number;
  report_interval_s: number;
  host: {
    os?: string;
    mem_used_pct?: number;
    disk_free_gb?: number;
    disk_total_gb?: number;
    uptime_s?: number;
    cpu_count?: number;
  } | null;
  created_at: string | null;
  services: LocalServiceRow[];
}

export interface ServiceInput {
  name: string;
  slug?: string;
  kind: "http" | "tcp";
  host: string;
  port: number;
  path: string;
  expected_status?: number | null;
  slow_ms: number;
  project_id?: number;
}

export const agentsApi = {
  list: () => api<LocalAgentRow[]>("/api/v1/agents"),
  create: (name: string) =>
    api<{ agent: LocalAgentRow; token: string }>("/api/v1/agents", {
      method: "POST",
      body: { name },
    }),
  remove: (id: number) =>
    api<{ ok: boolean }>(`/api/v1/agents/${id}`, { method: "DELETE" }),
  createService: (agentId: number, body: ServiceInput) =>
    api<LocalServiceRow>(`/api/v1/agents/${agentId}/services`, {
      method: "POST",
      body,
    }),
  updateService: (
    agentId: number,
    serviceId: number,
    body: Partial<ServiceInput> & { enabled?: boolean },
  ) =>
    api<LocalServiceRow>(`/api/v1/agents/${agentId}/services/${serviceId}`, {
      method: "PATCH",
      body,
    }),
  removeService: (agentId: number, serviceId: number) =>
    api<{ ok: boolean }>(`/api/v1/agents/${agentId}/services/${serviceId}`, {
      method: "DELETE",
    }),
};

/* ------------------------------------------------------------------ */
/* Monitoring settings (Batch 8 flap-damping)                          */
/* ------------------------------------------------------------------ */

export interface MonitoringSettings {
  flap_damping_enabled: boolean;
  flap_confirm_checks: number;
}

export const monitoringApi = {
  get: () => api<MonitoringSettings>("/api/v1/settings/monitoring"),
  put: (body: MonitoringSettings) =>
    api<MonitoringSettings>("/api/v1/settings/monitoring", {
      method: "PUT",
      body,
    }),
};
