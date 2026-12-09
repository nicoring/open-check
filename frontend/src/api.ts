// Typed client for the open-checker API. Types mirror src/open_checker/api/schemas.py.

export type Health = 'good' | 'watch' | 'critical' | 'unknown'
export type FindingState = 'new' | 'ongoing' | 'resolved'
export type RunStatus = 'queued' | 'running' | 'waiting' | 'succeeded' | 'failed'
export type FileKind = 'fact' | 'playbook' | 'rule' | 'agent' | 'dashboard' | 'query' | 'eval'
export type Autonomy = 'suggest' | 'auto_if_evals' | 'auto'
export type ToolPolicy = 'allow' | 'ask' | 'block'
export type Viz = 'timeseries' | 'bar' | 'stat' | 'table' | 'status' | 'text'

export interface SystemInfo {
  default_model: string
  demo_mode: boolean
  scheduler_enabled: boolean
  model_suggestions: string[]
}

export interface Project {
  id: number
  slug: string
  name: string
  description: string
  webhook_token: string
  created_at: string
}

export interface ProjectSummary extends Project {
  agent_count: number
  connector_count: number
  pending_reviews: number
  open_findings: number
  last_run_at: string | null
}

// ------------------------------------------------------------------ sources

export type ConnectorKind = 'mcp' | 'http' | 'demo'

export interface Connector {
  id: number
  project_id: number
  name: string
  kind: ConnectorKind
  description: string
  config: Record<string, unknown>
  tool_policy: Record<string, ToolPolicy>
  enabled: boolean
  created_at: string
}

export interface Tool {
  name: string
  description: string
  parameters: { properties?: Record<string, { type?: string; description?: string; default?: unknown }>; required?: string[] }
}

export interface ConnectorTest {
  ok: boolean
  error: string | null
  tools: Tool[]
}

export interface SourceCatalog {
  name: string
  description: string
  tools: Tool[]
  error: string | null
}

// ------------------------------------------------------------------ frames, queries, panels, dashboards

export interface FrameField {
  name: string
  type: 'time' | 'number' | 'string' | 'boolean' | 'other'
  values: unknown[]
}

export interface Frame {
  name: string
  fields: FrameField[]
}

export interface QuerySpec {
  source?: string
  tool?: string
  args?: Record<string, unknown>
  code?: string
  ref?: string
}

export interface Threshold {
  value: number
  status: 'good' | 'warning' | 'serious' | 'critical'
}

export interface PanelOptions {
  unit?: string
  decimals?: number
  scale?: number
  thresholds?: Threshold[]
  fields?: string[]
  reduce?: 'last' | 'first' | 'sum' | 'mean' | 'max' | 'min'
  highlight_from?: string
  series_by?: string
  status_field?: string
  note_field?: string
  content?: string
}

export interface PanelSpec {
  title?: string
  description?: string
  viz: Viz
  query?: QuerySpec
  data?: unknown
  options?: PanelOptions
  width?: 'full' | 'half' | 'third'
}

export interface ResolvedPanel {
  spec: PanelSpec
  frames: Frame[]
  error: string | null
}

export interface VariableSpec {
  name: string
  label?: string
  query?: QuerySpec
  values?: unknown[]
  value_field?: string
  text_field?: string
  default?: unknown
}

export interface Dashboard {
  slug: string
  path: string
  title: string
  description: string
  variables: VariableSpec[]
  panels: PanelSpec[]
}

export interface ResolvedVariable {
  name: string
  label: string
  options: { value: unknown; text: string }[]
  value: unknown
  error: string | null
}

export interface DashboardRender {
  dashboard: Dashboard
  variables: ResolvedVariable[]
  panels: ResolvedPanel[]
}

// ------------------------------------------------------------------ agents & runs

export interface Trigger {
  type: 'schedule' | 'webhook' | 'agent'
  cron?: string | null
  agent?: string | null
  when?: string | null
}

export interface Policy {
  approach: Autonomy
  facts: Autonomy
  rules: Autonomy
  playbooks: Autonomy
  instructions: Autonomy
  dashboards: Autonomy
  evals: Autonomy
}

export interface Agent {
  slug: string
  path: string
  name: string
  description: string
  preset: string | null
  sources: string[]
  skills: string[]
  tools: string[]
  model: string | null
  effective_model: string
  triggers: Trigger[]
  output: { findings: boolean; schema: Record<string, unknown> | null }
  limits: { requests: number; tool_calls: number; minutes: number }
  policy: Policy
  learning: Learning
  enabled: boolean
  /** What the person behind the agent cares about. Owned by humans. */
  goal: string
  /** How the agent goes about it, step by step. Learned and improved by the agent. */
  approach: string
  /** Everything else in the file body. */
  instructions: string
  next_run_at: string | null
  next_reflection_at: string | null
  last_run: RunBrief | null
  last_reflection: RunBrief | null
  eval_cases: number
}
export interface Learning {
  reflect: string | null
  lookback_days: number
}
export interface ApproachChange {
  revision_id: number
  created_at: string
  author: string
  reason: string
  proposal_id: number | null
  before: string
  after: string
}
export interface AgentLearning {
  approach_history: ApproachChange[]
  reflections: RunBrief[]
  pending: Proposal[]
}

export interface Preset {
  key: string
  label: string
  description: string
}

export interface RunBrief {
  id: number
  project_id: number
  agent: string
  agent_name: string
  trigger: string
  status: RunStatus
  model: string
  input: string
  error: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
  usage: { requests?: number; tool_calls?: number; input_tokens?: number; output_tokens?: number; source_calls?: number }
  parent_run_id: number | null
  eval_run_id: number | null
  summary: string | null
  open_findings: number
  labels: Record<string, number>
}

export interface Step {
  type: string
  title: string
  data: Record<string, unknown>
  duration_ms: number | null
  ok: boolean
}

export interface RunEvent extends Step {
  id: number
  created_at: string
}

export interface Evidence {
  source: string
  detail: string
}

export interface Finding {
  id: number
  run_id: number
  agent: string
  key: string
  position: number
  state: FindingState
  title: string
  labels: string[]
  entity: string | null
  data: {
    summary?: string
    evidence?: Evidence[]
    action?: string | null
    confidence?: number | null
  }
  first_seen_at: string
  feedback: 'useful' | 'not_useful' | null
  feedback_note: string | null
  created_at: string
}

export interface Comment {
  id: number
  target_type: string
  target_id: string
  run_id: number | null
  agent: string | null
  quote: string
  body: string
  kind: 'question' | 'correction' | 'note'
  conversation_id: number | null
  created_at: string
}

export interface ActionRequest {
  id: number
  run_id: number | null
  agent: string | null
  source: string
  tool: string
  args: Record<string, unknown>
  reason: string
  /** Set when the run is paused on this call: deciding resumes it. */
  tool_call_id: string | null
  status: 'pending' | 'approved' | 'rejected' | 'failed'
  note: string
  result: { value?: unknown; error?: string } | null
  created_at: string
  resolved_at: string | null
}

export interface RunDetail extends RunBrief {
  document: string | null
  data: Record<string, unknown> | null
  panels: ResolvedPanel[]
  events: RunEvent[]
  findings: Finding[]
  comments: Comment[]
  proposals: Proposal[]
  actions: ActionRequest[]
  snapshot_id: number | null
  children: RunBrief[]
}

export interface HomeData {
  project: Project
  agents: { agent: Agent; run: RunDetail | null }[]
  findings: Finding[]
  pending_reviews: number
  pending_actions: number
  running: RunBrief[]
}

// ------------------------------------------------------------------ workspace files

export interface FileInfo {
  path: string
  kind: FileKind
  title: string
  summary: string
  size: number
  updated_at: string
  error: string | null
}

export interface FileContent extends FileInfo {
  content: string
}

export interface Revision {
  id: number
  path: string
  previous: string | null
  content: string | null
  author: string
  reason: string
  proposal_id: number | null
  created_at: string
}

export interface Proposal {
  id: number
  path: string
  kind: FileKind
  mode: 'append' | 'replace' | 'delete'
  content: string
  reason: string
  source: 'run' | 'reflect' | 'chat' | 'comment' | 'user'
  source_ref: string | null
  agent: string | null
  status: 'pending' | 'accepted' | 'rejected'
  resolution: string | null
  eval_run_id: number | null
  created_at: string
  resolved_at: string | null
  current: string | null
  after: string | null
  eval: EvalRun | null
}

// ------------------------------------------------------------------ evals

export interface Expectation {
  finding?: string
  no_finding?: string
  mentions?: string
  not_mentions?: string
  max_tool_calls?: number
  judge?: string
}

export interface CheckResult {
  expectation: string
  passed: boolean | null
  detail: string
}

export interface CaseResult {
  case: string
  title?: string
  agent?: string
  variant: 'current' | 'proposed'
  run_id: number | null
  passed: boolean | null
  error: string | null
  checks: CheckResult[]
}

export interface EvalCase {
  path: string
  agent: string
  title: string
  description: string
  input: string
  snapshot: number | null
  expect: Expectation[]
  last: (CaseResult & { eval_run_id: number; at: string }) | null
}

export interface EvalRun {
  id: number
  proposal_id: number | null
  cases: string[]
  status: 'queued' | 'running' | 'done' | 'failed'
  results: CaseResult[]
  summary: { total?: number; current?: number; proposed?: number; regressions?: string[]; improvements?: string[] }
  error: string | null
  created_at: string
  finished_at: string | null
}

export interface Snapshot {
  id: number
  run_id: number | null
  taken_on: string
  created_at: string
  sources: string[]
  calls: number
}

// ------------------------------------------------------------------ conversations

export interface ChatMessage {
  id: number
  role: 'user' | 'assistant'
  content: string
  steps: Step[]
  status: 'pending' | 'done' | 'error'
  created_at: string
}

export interface Conversation {
  id: number
  project_id: number
  agent: string
  run_id: number | null
  finding_key: string | null
  title: string
  created_at: string
}

export interface ConversationDetail extends Conversation {
  messages: ChatMessage[]
  proposals: Proposal[]
}

// ------------------------------------------------------------------ client

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(method: string, url: string, body?: unknown): Promise<T> {
  const res = await fetch(url, {
    method,
    headers: body !== undefined ? { 'Content-Type': 'application/json' } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`
    try {
      const data = (await res.json()) as { detail?: unknown }
      if (typeof data.detail === 'string') message = data.detail
      else if (Array.isArray(data.detail))
        message = data.detail.map((d: { loc?: unknown[]; msg?: string }) => `${(d.loc ?? []).slice(1).join('.')}: ${d.msg}`).join('; ')
    } catch {
      // not JSON
    }
    throw new ApiError(res.status, message)
  }
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

const get = <T>(url: string) => request<T>('GET', url)
const post = <T>(url: string, body?: unknown) => request<T>('POST', url, body ?? {})
const put = <T>(url: string, body: unknown) => request<T>('PUT', url, body)
const patch = <T>(url: string, body: unknown) => request<T>('PATCH', url, body)
const del = (url: string) => request<void>('DELETE', url)
const q = (params: Record<string, string | number | boolean | undefined | null>) =>
  new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== '').map(([k, v]) => [k, String(v)])).toString()
const enc = (path: string) => path.split('/').map(encodeURIComponent).join('/')

export interface LLMProvider {
  id: string
  kind: string
  label: string
  base_url: string | null
  has_key: boolean
  key_hint: string
}

export interface LLMKind {
  kind: string
  label: string
  needs_key: boolean
  needs_base_url: boolean
  suggestions: string[]
  key_url: string
}

export interface LLMConfig {
  providers: LLMProvider[]
  default_model: string | null
  effective_model: string
  demo_mode: boolean
  kinds: LLMKind[]
  suggestions: string[]
}

export const api = {
  system: () => get<SystemInfo>('/api/system'),

  llm: () => get<LLMConfig>('/api/llm'),
  saveProvider: (id: string, body: { kind: string; api_key?: string | null; base_url?: string | null }) =>
    put<LLMConfig>(`/api/llm/providers/${encodeURIComponent(id)}`, body),
  deleteProvider: (id: string) => request<LLMConfig>('DELETE', `/api/llm/providers/${encodeURIComponent(id)}`),
  setDefaultModel: (model: string | null) => put<LLMConfig>('/api/llm/default', { model }),
  providerModels: (id: string) => get<string[]>(`/api/llm/providers/${encodeURIComponent(id)}/models`),
  testModel: (model: string) => post<{ ok: boolean; message: string; ms: number }>('/api/llm/test', { model }),

  projects: () => get<ProjectSummary[]>('/api/projects'),
  project: (id: number) => get<Project>(`/api/projects/${id}`),
  createProject: (body: { name: string; description: string }) => post<Project>('/api/projects', body),
  updateProject: (id: number, body: Partial<Pick<Project, 'name' | 'description'>>) => patch<Project>(`/api/projects/${id}`, body),
  deleteProject: (id: number) => del(`/api/projects/${id}`),
  createDemo: () => post<Project>('/api/demo'),
  home: (pid: number) => get<HomeData>(`/api/projects/${pid}/home`),

  connectors: (pid: number) => get<Connector[]>(`/api/projects/${pid}/connectors`),
  createConnector: (pid: number, body: Omit<Connector, 'id' | 'project_id' | 'created_at'>) =>
    post<Connector>(`/api/projects/${pid}/connectors`, body),
  updateConnector: (id: number, body: Partial<Pick<Connector, 'description' | 'config' | 'enabled' | 'tool_policy'>>) =>
    patch<Connector>(`/api/connectors/${id}`, body),
  deleteConnector: (id: number) => del(`/api/connectors/${id}`),
  testConnector: (id: number) => post<ConnectorTest>(`/api/connectors/${id}/test`),
  catalog: (pid: number) => get<SourceCatalog[]>(`/api/projects/${pid}/catalog`),

  presets: () => get<Preset[]>('/api/presets'),
  agents: (pid: number) => get<{ agents: Agent[]; invalid: Record<string, string> }>(`/api/projects/${pid}/agents`),
  agent: (pid: number, slug: string) => get<Agent>(`/api/projects/${pid}/agents/${slug}`),
  createAgent: (pid: number, body: { name: string; preset: string; description?: string }) =>
    post<Agent>(`/api/projects/${pid}/agents`, body),
  updateAgent: (pid: number, slug: string, body: Partial<Agent>) => put<Agent>(`/api/projects/${pid}/agents/${slug}`, body),
  deleteAgent: (pid: number, slug: string) => del(`/api/projects/${pid}/agents/${slug}`),
  startRun: (pid: number, slug: string, input = '') => post<RunBrief>(`/api/projects/${pid}/agents/${slug}/runs`, { input }),
  reflect: (pid: number, slug: string) => post<RunBrief>(`/api/projects/${pid}/agents/${slug}/reflect`),
  learning: (pid: number, slug: string) => get<AgentLearning>(`/api/projects/${pid}/agents/${slug}/learning`),

  runs: (pid: number, params: { agent?: string; include_evals?: boolean; limit?: number } = {}) =>
    get<RunBrief[]>(`/api/projects/${pid}/runs?${q(params)}`),
  run: (id: number) => get<RunDetail>(`/api/runs/${id}`),
  findingHistory: (pid: number, key: string, agent?: string) => get<Finding[]>(`/api/projects/${pid}/findings?${q({ key, agent })}`),
  feedback: (findingId: number, body: { verdict: Finding['feedback']; note?: string }) =>
    post<Finding>(`/api/findings/${findingId}/feedback`, body),
  comments: (pid: number) => get<Comment[]>(`/api/projects/${pid}/comments`),
  addComment: (
    pid: number,
    body: { target_type: string; target_id: string; body: string; kind: Comment['kind']; quote?: string; run_id?: number },
  ) => post<Comment>(`/api/projects/${pid}/comments`, body),

  actions: (pid: number) => get<ActionRequest[]>(`/api/projects/${pid}/actions`),
  approveAction: (id: number, note = '') => post<ActionRequest>(`/api/actions/${id}/approve`, { note }),
  rejectAction: (id: number, note = '') => post<ActionRequest>(`/api/actions/${id}/reject`, { note }),
  snapshots: (pid: number) => get<Snapshot[]>(`/api/projects/${pid}/snapshots`),

  files: (pid: number) => get<FileInfo[]>(`/api/projects/${pid}/files`),
  file: (pid: number, path: string) => get<FileContent>(`/api/projects/${pid}/files/${enc(path)}`),
  saveFile: (pid: number, path: string, content: string, reason = '') =>
    put<FileContent>(`/api/projects/${pid}/files/${enc(path)}`, { content, reason }),
  deleteFile: (pid: number, path: string) => del(`/api/projects/${pid}/files/${enc(path)}`),
  proposeFile: (pid: number, path: string, body: { content: string; mode?: 'append' | 'replace'; reason?: string }) =>
    post<Proposal>(`/api/projects/${pid}/proposals/${enc(path)}`, body),
  history: (pid: number, path?: string) => get<Revision[]>(`/api/projects/${pid}/history?${q({ path })}`),
  revert: (revisionId: number) => post<Revision>(`/api/revisions/${revisionId}/revert`),
  proposals: (pid: number, status: 'pending' | 'accepted' | 'rejected' | 'all' = 'pending') =>
    get<Proposal[]>(`/api/projects/${pid}/proposals?${q({ status })}`),
  acceptProposal: (id: number, content?: string) => post<Proposal>(`/api/proposals/${id}/accept`, { content: content ?? null }),
  rejectProposal: (id: number) => post<Proposal>(`/api/proposals/${id}/reject`),
  evaluateProposal: (id: number) => post<EvalRun>(`/api/proposals/${id}/evaluate`),

  dashboards: (pid: number) => get<Dashboard[]>(`/api/projects/${pid}/dashboards`),
  renderDashboard: (pid: number, slug: string, vars: Record<string, string>) =>
    get<DashboardRender>(`/api/projects/${pid}/dashboards/${slug}/render?${q(vars)}`),
  query: (pid: number, query: QuerySpec, variables: Record<string, unknown> = {}) =>
    post<{ frames: Frame[]; error: string | null }>(`/api/projects/${pid}/query`, { query, variables }),

  evals: (pid: number, agent?: string) => get<{ cases: EvalCase[]; invalid: Record<string, string> }>(`/api/projects/${pid}/evals?${q({ agent })}`),
  runEvals: (pid: number, body: { cases?: string[]; agent?: string }) => post<EvalRun>(`/api/projects/${pid}/evals/run`, body),
  evalRuns: (pid: number) => get<EvalRun[]>(`/api/projects/${pid}/eval-runs`),
  evalRun: (id: number) => get<EvalRun>(`/api/eval-runs/${id}`),
  saveRunAsCase: (runId: number, body: { title: string; expect: Expectation[]; input?: string }) =>
    post<{ path: string }>(`/api/runs/${runId}/case`, body),

  conversations: (pid: number) => get<Conversation[]>(`/api/projects/${pid}/conversations`),
  conversation: (id: number) => get<ConversationDetail>(`/api/conversations/${id}`),
  createConversation: (
    pid: number,
    body: { agent?: string; run_id?: number; finding_key?: string; title?: string; message?: string },
  ) => post<ConversationDetail>(`/api/projects/${pid}/conversations`, body),
  sendMessage: (cid: number, content: string) => post<ConversationDetail>(`/api/conversations/${cid}/messages`, { content }),
  deleteConversation: (id: number) => del(`/api/conversations/${id}`),
}
