// Typed client for the open-checker API. Types mirror src/open_checker/api/schemas.py.

export type Health = 'good' | 'watch' | 'critical' | 'unknown'
export type Severity = 'info' | 'low' | 'medium' | 'high' | 'critical'
export type InsightState = 'new' | 'ongoing' | 'resolved'
export type RunStatus = 'queued' | 'running' | 'succeeded' | 'failed'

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
  auto_apply_learnings: boolean
  created_at: string
}

export interface ProjectSummary extends Project {
  flow_count: number
  connector_count: number
  pending_proposals: number
  health: Health | null
  headline: string | null
  last_run_at: string | null
}

export type ConnectorKind = 'mcp' | 'http' | 'demo'

export interface Connector {
  id: number
  project_id: number
  name: string
  kind: ConnectorKind
  description: string
  config: Record<string, unknown>
  enabled: boolean
  created_at: string
}

export interface Tool {
  name: string
  description: string
  parameters: Record<string, unknown>
}

export interface ConnectorTest {
  ok: boolean
  error: string | null
  tools: Tool[]
}

export interface Flow {
  id: number
  project_id: number
  name: string
  description: string
  instructions: string
  audience: string
  connector_ids: number[]
  schedule: string | null
  model: string | null
  code_mode: boolean
  enabled: boolean
  created_at: string
  next_run_at: string | null
  effective_model: string
}

export interface FlowSummary extends Flow {
  last_run: RunBrief | null
  last_check: RunBrief | null
}

export type FlowInput = Pick<
  Flow,
  'name' | 'description' | 'instructions' | 'audience' | 'connector_ids' | 'schedule' | 'model' | 'code_mode' | 'enabled'
>

export interface Usage {
  requests?: number
  tool_calls?: number
  input_tokens?: number
  output_tokens?: number
}

export interface RunBrief {
  id: number
  flow_id: number
  project_id: number
  kind: 'check' | 'training'
  trigger: 'manual' | 'schedule'
  status: RunStatus
  model: string
  created_at: string
  started_at: string | null
  finished_at: string | null
  error: string | null
  usage: Usage
  headline: string | null
  health: Health | null
  insight_count: number
  flow_name: string
}

export interface Evidence {
  source: string
  detail: string
}

export interface InsightData {
  key: string
  title: string
  kind: 'risk' | 'opportunity' | 'incident' | 'trend' | 'data_quality'
  severity: Severity
  entity: string | null
  summary: string
  evidence: Evidence[]
  recommended_action: string | null
  confidence: number
}

export interface Insight {
  id: number
  run_id: number
  flow_id: number
  key: string
  state: InsightState
  severity: Severity
  title: string
  entity: string | null
  data: InsightData
  first_seen_at: string
  created_at: string
  feedback: 'useful' | 'not_useful' | null
  feedback_note: string | null
}

export interface KpiItem {
  label: string
  value: string
  delta: string | null
  sentiment: 'good' | 'bad' | 'neutral'
}

export type Block =
  | { type: 'kpis'; title: string | null; items: KpiItem[] }
  | { type: 'markdown'; title: string | null; body: string }
  | { type: 'table'; title: string; columns: string[]; rows: (string | number | null)[][] }
  | {
      type: 'timeseries'
      title: string
      unit: string | null
      series: { name: string; points: { t: string; v: number | null }[] }[]
      highlight_from: string | null
    }
  | { type: 'entities'; title: string; items: { entity: string; health: Health; note: string }[] }

export interface LearningProposal {
  page: string
  title: string
  content: string
  reason: string
}

export interface Report {
  headline: string
  health: Health
  tldr: string[]
  insights: InsightData[]
  blocks: Block[]
  all_clear: string[]
  learnings: LearningProposal[]
}

export interface TrainingResult {
  summary: string
  learnings: LearningProposal[]
  open_questions: string[]
}

export interface RunEvent {
  id: number
  ts: string
  type: 'tool' | 'code' | 'wiki' | 'note' | 'error'
  title: string
  data: Record<string, unknown>
  duration_ms: number | null
  ok: boolean
}

export interface Proposal {
  id: number
  project_id: number
  page: string
  title: string
  content: string
  reason: string
  source: 'run' | 'training' | 'feedback' | 'chat'
  source_ref: string | null
  status: 'pending' | 'accepted' | 'rejected'
  created_at: string
  resolved_at: string | null
  current: string | null
  after: string | null
}

export interface RunDetail extends RunBrief {
  report: Report | null
  training: TrainingResult | null
  guidance: string
  insights: Insight[]
  events: RunEvent[]
  proposals: Proposal[]
}

export interface FlowBriefing {
  flow: Flow
  run: RunBrief | null
  insights: Insight[]
  running: boolean
}

export interface Briefing {
  project: Project
  health: Health
  flows: FlowBriefing[]
  top_insights: Insight[]
  pending_proposals: number
}

export interface Step {
  type: string
  title: string
  data: Record<string, unknown>
  duration_ms: number | null
  ok: boolean
}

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
  flow_id: number | null
  run_id: number | null
  insight_key: string | null
  title: string
  created_at: string
}

export interface ConversationDetail extends Conversation {
  messages: ChatMessage[]
  proposals: Proposal[]
}

export interface WikiPage {
  path: string
  title: string
  size: number
  updated_at: string
}

export interface PageContent {
  path: string
  title: string
  content: string
}

export interface Revision {
  id: number
  page: string
  previous: string | null
  content: string | null
  author: 'user' | 'agent'
  reason: string
  proposal_id: number | null
  created_at: string
}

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
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!res.ok) {
    let message = res.statusText
    try {
      const data = (await res.json()) as { detail?: unknown }
      if (typeof data.detail === 'string') message = data.detail
      else if (Array.isArray(data.detail))
        message = data.detail
          .map((d: { loc?: unknown[]; msg?: string }) => `${(d.loc ?? []).slice(1).join('.')}: ${d.msg ?? ''}`)
          .join('; ')
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, message)
  }
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

const get = <T>(url: string) => request<T>('GET', url)
const post = <T>(url: string, body: unknown = {}) => request<T>('POST', url, body)
const patch = <T>(url: string, body: unknown) => request<T>('PATCH', url, body)
const put = <T>(url: string, body: unknown) => request<T>('PUT', url, body)
const del = (url: string) => request<void>('DELETE', url)
const q = (params: Record<string, string | number | undefined>) => {
  const s = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v !== undefined) s.set(k, String(v))
  return s.toString()
}

export const api = {
  system: () => get<SystemInfo>('/api/system'),

  projects: () => get<ProjectSummary[]>('/api/projects'),
  project: (id: number) => get<Project>(`/api/projects/${id}`),
  createProject: (body: { name: string; description: string }) => post<Project>('/api/projects', body),
  updateProject: (id: number, body: Partial<Pick<Project, 'name' | 'description' | 'auto_apply_learnings'>>) =>
    patch<Project>(`/api/projects/${id}`, body),
  deleteProject: (id: number) => del(`/api/projects/${id}`),
  createDemo: () => post<Project>('/api/demo'),
  briefing: (id: number) => get<Briefing>(`/api/projects/${id}/briefing`),

  connectors: (pid: number) => get<Connector[]>(`/api/projects/${pid}/connectors`),
  createConnector: (pid: number, body: Omit<Connector, 'id' | 'project_id' | 'created_at'>) =>
    post<Connector>(`/api/projects/${pid}/connectors`, body),
  updateConnector: (id: number, body: Partial<Pick<Connector, 'description' | 'config' | 'enabled'>>) =>
    patch<Connector>(`/api/connectors/${id}`, body),
  deleteConnector: (id: number) => del(`/api/connectors/${id}`),
  testConnector: (id: number) => post<ConnectorTest>(`/api/connectors/${id}/test`),

  flows: (pid: number) => get<FlowSummary[]>(`/api/projects/${pid}/flows`),
  flow: (id: number) => get<Flow>(`/api/flows/${id}`),
  createFlow: (pid: number, body: FlowInput) => post<Flow>(`/api/projects/${pid}/flows`, body),
  updateFlow: (id: number, body: Partial<FlowInput>) => patch<Flow>(`/api/flows/${id}`, body),
  deleteFlow: (id: number) => del(`/api/flows/${id}`),
  startRun: (flowId: number, body: { kind: 'check' | 'training'; guidance?: string }) =>
    post<RunBrief>(`/api/flows/${flowId}/runs`, body),
  flowRuns: (flowId: number) => get<RunBrief[]>(`/api/flows/${flowId}/runs`),
  projectRuns: (pid: number) => get<RunBrief[]>(`/api/projects/${pid}/runs`),
  run: (id: number) => get<RunDetail>(`/api/runs/${id}`),
  insightHistory: (flowId: number, key: string) =>
    get<Insight[]>(`/api/flows/${flowId}/insights/${encodeURIComponent(key)}/history`),
  feedback: (insightId: number, body: { feedback: Insight['feedback']; note?: string; remember?: boolean }) =>
    post<Insight>(`/api/insights/${insightId}/feedback`, body),

  conversations: (pid: number) => get<Conversation[]>(`/api/projects/${pid}/conversations`),
  conversation: (id: number) => get<ConversationDetail>(`/api/conversations/${id}`),
  createConversation: (
    pid: number,
    body: { flow_id?: number; run_id?: number; insight_key?: string; title?: string; message?: string },
  ) => post<ConversationDetail>(`/api/projects/${pid}/conversations`, body),
  sendMessage: (cid: number, content: string) =>
    post<ConversationDetail>(`/api/conversations/${cid}/messages`, { content }),
  deleteConversation: (id: number) => del(`/api/conversations/${id}`),

  pages: (pid: number) => get<WikiPage[]>(`/api/projects/${pid}/wiki`),
  page: (pid: number, path: string) => get<PageContent>(`/api/projects/${pid}/wiki/page?${q({ path })}`),
  savePage: (pid: number, body: { path: string; content: string; reason?: string }) =>
    put<PageContent>(`/api/projects/${pid}/wiki/page`, body),
  deletePage: (pid: number, path: string) => del(`/api/projects/${pid}/wiki/page?${q({ path })}`),
  history: (pid: number, path?: string) => get<Revision[]>(`/api/projects/${pid}/wiki/history?${q({ path })}`),
  revert: (revisionId: number) => post<Revision>(`/api/wiki/revisions/${revisionId}/revert`),
  proposals: (pid: number, status: 'pending' | 'accepted' | 'rejected' | 'all' = 'pending') =>
    get<Proposal[]>(`/api/projects/${pid}/wiki/proposals?${q({ status })}`),
  acceptProposal: (id: number, content?: string) =>
    post<Proposal>(`/api/wiki/proposals/${id}/accept`, content === undefined ? {} : { content }),
  rejectProposal: (id: number) => post<Proposal>(`/api/wiki/proposals/${id}/reject`),
}
