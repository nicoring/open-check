import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, type Agent, type Autonomy, type Policy, type Trigger } from '../api'
import { Diff, ProposalCard } from '../components/proposals'
import { DocumentView } from '../components/document'
import { FindingCard } from '../components/findings'
import { AskDrawer, RunButton, RunList, RunProgress } from '../components/runs'
import { Button, Card, EmptyState, ErrorNote, Field, Icon, Loading, Markdown, PageHeader, SectionTitle } from '../ui'
import { cx, findingRank, inputCls, relTime } from '../lib'
import { useProjectId, useSystem } from '../hooks'
import { EvalCaseList } from './Evals'

type Tab = 'output' | 'how' | 'runs' | 'tests' | 'configure'

export function AgentPage() {
  const pid = useProjectId()
  const { slug = '' } = useParams()
  const [params, setParams] = useSearchParams()
  const tab = (params.get('tab') as Tab | null) ?? 'output'
  const agent = useQuery({ queryKey: ['agent', pid, slug], queryFn: () => api.agent(pid, slug) })
  const [running, setRunning] = useState<number | null>(null)
  if (agent.isLoading) return <Loading />
  if (agent.error) return <ErrorNote error={agent.error} />
  const a = agent.data!
  const tabs: { id: Tab; label: string }[] = [
    { id: 'output', label: 'Latest output' },
    { id: 'how', label: 'Goal & approach' },
    { id: 'runs', label: 'Runs' },
    { id: 'tests', label: `Tests (${a.eval_cases})` },
    { id: 'configure', label: 'Configure' },
  ]
  return (
    <div>
      <PageHeader
        title={a.name}
        subtitle={
          <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span>{a.description}</span>
            <span className="font-mono text-xs">{a.path}</span>
            {!a.enabled ? <span className="text-warning-ink">disabled</span> : null}
            {a.next_run_at ? <span className="text-xs">next run {relTime(a.next_run_at)}</span> : null}
          </span>
        }
        actions={
          <span className="flex items-start gap-2">
            <ReflectButton agent={a} projectId={pid} onStarted={setRunning} />
            <RunButton projectId={pid} agent={a.slug} withInput onStarted={setRunning} />
          </span>
        }
      />
      {running ? (
        <div className="mb-6">
          <RunProgress runId={running} />
        </div>
      ) : null}
      <div className="mb-6 flex gap-1 border-b border-stone-200">
        {tabs.map((t) => (
          <button
            key={t.id}
            onClick={() => setParams({ tab: t.id })}
            className={cx('-mb-px border-b-2 px-3 py-2 text-sm font-medium', tab === t.id ? 'border-stone-900 text-stone-900' : 'border-transparent text-stone-500 hover:text-stone-800')}
          >
            {t.label}
          </button>
        ))}
      </div>
      {tab === 'output' ? <OutputTab agent={a} projectId={pid} /> : null}
      {tab === 'how' ? <HowTab agent={a} projectId={pid} onReflect={setRunning} /> : null}
      {tab === 'runs' ? <RunsTab agent={a} projectId={pid} /> : null}
      {tab === 'tests' ? <EvalCaseList projectId={pid} agent={a.slug} /> : null}
      {tab === 'configure' ? <ConfigureTab key={[a.path, a.goal.length, a.approach.length, a.instructions.length].join(':')} agent={a} projectId={pid} /> : null}
    </div>
  )
}

function OutputTab({ agent, projectId }: { agent: Agent; projectId: number }) {
  const runId = agent.last_run?.status === 'succeeded' ? agent.last_run.id : null
  const run = useQuery({ queryKey: ['run', runId], queryFn: () => api.run(runId!), enabled: runId !== null })
  const runs = useQuery({ queryKey: ['runs', projectId, agent.slug], queryFn: () => api.runs(projectId, { agent: agent.slug, limit: 30 }), enabled: !runId })
  const [asking, setAsking] = useState<{ open: boolean; finding: import('../api').Finding | null }>({ open: false, finding: null })
  if (!agent.last_run)
    return (
      <EmptyState icon="play" title="No output yet" action={<RunButton projectId={projectId} agent={agent.slug} />}>
        Run the agent to see what it produces. Then correct it, comment on it, and turn good runs into tests.
      </EmptyState>
    )
  if (!runId) {
    const ok = runs.data?.find((r) => r.status === 'succeeded')
    return (
      <div className="space-y-3">
        <ErrorNote error={agent.last_run.error ?? `The last run is ${agent.last_run.status}.`} />
        {ok ? (
          <Link className="text-sm text-sky-700 hover:underline" to={`/p/${projectId}/runs/${ok.id}`}>
            Open the last successful run (#{ok.id})
          </Link>
        ) : null}
      </div>
    )
  }
  if (run.isLoading || !run.data) return <Loading />
  const r = run.data
  const open = r.findings.filter((f) => f.state !== 'resolved').sort((a, b) => findingRank(a) - findingRank(b))
  const resolved = r.findings.filter((f) => f.state === 'resolved')
  return (
    <div className="grid gap-8 lg:grid-cols-5">
      <div className="lg:col-span-3">
        <SectionTitle
          action={
            <span className="flex items-center gap-3 text-xs">
              <button className="text-stone-600 hover:underline" onClick={() => setAsking({ open: true, finding: null })}>
                Ask about it
              </button>
              <Link className="text-stone-500 hover:underline" to={`/p/${projectId}/runs/${r.id}`}>
                Run #{r.id} · {relTime(r.finished_at)} →
              </Link>
            </span>
          }
        >
          Document
        </SectionTitle>
        <Card className="p-6">{r.document ? <DocumentView document={r.document} panels={r.panels} /> : <p className="text-sm text-stone-500">No document.</p>}</Card>
        {r.data ? (
          <div className="mt-6">
            <SectionTitle>Structured data</SectionTitle>
            <pre className="max-h-96 overflow-auto rounded-xl border border-stone-200 bg-white p-4 text-xs">{JSON.stringify(r.data, null, 2)}</pre>
          </div>
        ) : null}
      </div>
      <div className="space-y-3 lg:col-span-2">
        {agent.output.findings ? (
          <>
            <SectionTitle>Findings ({open.length} open)</SectionTitle>
            {open.map((f, i) => (
              <FindingCard key={f.id} finding={f} projectId={projectId} defaultOpen={i === 0} onAsk={(x) => setAsking({ open: true, finding: x })} />
            ))}
            {resolved.length ? (
              <>
                <div className="pt-2 text-xs font-semibold tracking-wider text-stone-500 uppercase">Resolved since last run</div>
                {resolved.map((f) => (
                  <FindingCard key={f.id} finding={f} projectId={projectId} />
                ))}
              </>
            ) : null}
          </>
        ) : (
          <Card className="p-4 text-sm text-stone-600">
            This agent writes a document only. Turn on <em>findings</em> in Configure to have it track issues across runs.
          </Card>
        )}
      </div>
      <AskDrawer projectId={projectId} agent={agent.slug} runId={r.id} finding={asking.finding} open={asking.open} onClose={() => setAsking({ open: false, finding: null })} />
    </div>
  )
}

function ReflectButton({ agent, projectId, onStarted }: { agent: Agent; projectId: number; onStarted?: (id: number) => void }) {
  const qc = useQueryClient()
  const m = useMutation({
    mutationFn: () => api.reflect(projectId, agent.slug),
    onSuccess: (r) => {
      void qc.invalidateQueries()
      onStarted?.(r.id)
    },
  })
  return (
    <span className="inline-flex flex-col items-end gap-1">
      <Button icon="sparkle" loading={m.isPending} onClick={() => m.mutate()} title="Review recent runs, feedback and test results, and improve the approach">
        Reflect now
      </Button>
      {m.error ? <span className="text-xs text-critical-ink">{(m.error as Error).message}</span> : null}
    </span>
  )
}

/** The agent's goal (yours), its learned approach, and how that approach evolved. */
function HowTab({ agent, projectId, onReflect }: { agent: Agent; projectId: number; onReflect: (id: number) => void }) {
  const learning = useQuery({ queryKey: ['learning', projectId, agent.slug], queryFn: () => api.learning(projectId, agent.slug) })
  const [, setParams] = useSearchParams()
  const l = learning.data
  const policy = AUTONOMY.find((x) => x.key === agent.policy.approach)?.label ?? agent.policy.approach
  return (
    <div className="grid gap-8 lg:grid-cols-5">
      <div className="space-y-6 lg:col-span-3">
        <section>
          <SectionTitle action={<span className="text-xs text-stone-500">set by you · the agent never changes it</span>}>Goal</SectionTitle>
          <Card className="p-5">
            {agent.goal ? (
              <Markdown>{agent.goal}</Markdown>
            ) : (
              <p className="text-sm text-stone-500">
                No goal yet. Write down what you care about —{' '}
                <button className="text-sky-700 hover:underline" onClick={() => setParams({ tab: 'configure' })}>
                  in Configure
                </button>
                .
              </p>
            )}
          </Card>
        </section>
        <section>
          <SectionTitle action={<span className="text-xs text-stone-500">learned · its changes: {policy.toLowerCase()}</span>}>Approach</SectionTitle>
          <Card className="p-5">
            {agent.approach ? (
              <Markdown>{agent.approach}</Markdown>
            ) : (
              <p className="text-sm text-stone-500">No approach yet: the agent works from its goal and notes, and proposes an approach when it reflects.</p>
            )}
          </Card>
        </section>
        {agent.instructions ? (
          <section>
            <SectionTitle>Notes</SectionTitle>
            <Card className="p-5">
              <Markdown>{agent.instructions}</Markdown>
            </Card>
          </section>
        ) : null}
      </div>
      <div className="space-y-6 lg:col-span-2">
        <section>
          <SectionTitle>Reflection</SectionTitle>
          <Card className="space-y-3 p-4 text-sm">
            <p className="text-stone-600">
              When it reflects, the agent reads its recent runs, your feedback and corrections, approvals and test results, then improves its approach and
              tidies its memory (merging notes, folding its rules into the approach). Changes to the goal always wait for you.
            </p>
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-stone-500">
              <span>
                {agent.learning.reflect ? (
                  <>
                    Scheduled <code className="font-mono">{agent.learning.reflect}</code> (UTC)
                    {agent.next_reflection_at ? ` · next ${relTime(agent.next_reflection_at)}` : ''}
                  </>
                ) : (
                  'Only on demand'
                )}
                {agent.last_reflection ? ` · last ${relTime(agent.last_reflection.created_at)}` : ''}
              </span>
              <ReflectButton agent={agent} projectId={projectId} onStarted={onReflect} />
            </div>
          </Card>
        </section>
        {l?.pending.length ? (
          <section className="space-y-2">
            <SectionTitle>Waiting for you ({l.pending.length})</SectionTitle>
            {l.pending.map((p) => (
              <ProposalCard key={p.id} proposal={p} projectId={projectId} />
            ))}
          </section>
        ) : null}
        <section>
          <SectionTitle>How the approach evolved</SectionTitle>
          {learning.isLoading ? <Loading /> : null}
          {l && !l.approach_history.length ? <Card className="p-4 text-sm text-stone-500">No changes yet.</Card> : null}
          <div className="space-y-3">
            {l?.approach_history.map((c) => (
              <Card key={c.revision_id} className="space-y-2 p-4">
                <div className="flex flex-wrap items-center gap-x-2 text-xs text-stone-500">
                  <span className="font-medium text-stone-700">{c.author.startsWith('agent:') ? 'The agent' : c.author === 'system' ? 'Setup' : 'You'}</span>
                  <span>· {relTime(c.created_at)}</span>
                  {c.proposal_id ? <span>· proposal #{c.proposal_id}</span> : null}
                </div>
                {c.reason ? <p className="text-sm text-stone-700">{c.reason}</p> : null}
                <Diff before={c.before} after={c.after} />
              </Card>
            ))}
          </div>
        </section>
        {l?.reflections.length ? (
          <section>
            <SectionTitle>Reflections</SectionTitle>
            <RunList runs={l.reflections} showAgent={false} />
          </section>
        ) : null}
      </div>
    </div>
  )
}

function RunsTab({ agent, projectId }: { agent: Agent; projectId: number }) {
  const runs = useQuery({ queryKey: ['runs', projectId, agent.slug], queryFn: () => api.runs(projectId, { agent: agent.slug, limit: 100 }) })
  if (runs.isLoading) return <Loading />
  return <RunList runs={runs.data ?? []} showAgent={false} />
}

// ------------------------------------------------------------------ configure

const TOOL_GROUPS: { key: string; label: string; hint: string }[] = [
  { key: 'sources', label: 'Sources', hint: 'Call tools of the connected sources.' },
  { key: 'code', label: 'Code', hint: 'Run Python in a sandbox that can call sources, to join and compute across them.' },
  { key: 'knowledge', label: 'Knowledge', hint: 'Search and read workspace files, and propose changes.' },
  { key: 'dashboards', label: 'Dashboards', hint: 'Run dashboards and saved queries.' },
  { key: 'workspace', label: 'History', hint: 'Read past runs, feedback and test results (for reflection).' },
  { key: 'agents', label: 'Other agents', hint: 'Hand work over to other agents and use their output.' },
]

const POLICY_KINDS: { key: keyof Policy; label: string }[] = [
  { key: 'approach', label: 'Its approach' },
  { key: 'facts', label: 'Facts' },
  { key: 'rules', label: 'Rules' },
  { key: 'playbooks', label: 'Playbooks' },
  { key: 'instructions', label: 'Its notes & settings' },
  { key: 'dashboards', label: 'Dashboards & queries' },
  { key: 'evals', label: 'Test cases' },
]

const AUTONOMY: { key: Autonomy; label: string }[] = [
  { key: 'suggest', label: 'Suggest — I review' },
  { key: 'auto_if_evals', label: 'Apply if tests pass' },
  { key: 'auto', label: 'Apply directly' },
]

function ConfigureTab({ agent, projectId }: { agent: Agent; projectId: number }) {
  const qc = useQueryClient()
  const nav = useNavigate()
  const sys = useSystem()
  const files = useQuery({ queryKey: ['files', projectId], queryFn: () => api.files(projectId) })
  const catalog = useQuery({ queryKey: ['catalog', projectId], queryFn: () => api.catalog(projectId) })
  const agents = useQuery({ queryKey: ['agents', projectId], queryFn: () => api.agents(projectId) })
  const project = useQuery({ queryKey: ['project', projectId], queryFn: () => api.project(projectId) })
  const [name, setName] = useState(agent.name)
  const [description, setDescription] = useState(agent.description)
  const [goal, setGoal] = useState(agent.goal)
  const [approach, setApproach] = useState(agent.approach)
  const [instructions, setInstructions] = useState(agent.instructions)
  const [reflect, setReflect] = useState(agent.learning.reflect ?? '')
  const [lookback, setLookback] = useState(agent.learning.lookback_days)
  const [tools, setTools] = useState(agent.tools)
  const [sources, setSources] = useState(agent.sources)
  const [skills, setSkills] = useState(agent.skills)
  const [model, setModel] = useState(agent.model ?? '')
  const [triggers, setTriggers] = useState<Trigger[]>(agent.triggers)
  const [findings, setFindings] = useState(agent.output.findings)
  const [schema, setSchema] = useState(agent.output.schema ? JSON.stringify(agent.output.schema, null, 2) : '')
  const [policy, setPolicy] = useState(agent.policy)
  const [limits, setLimits] = useState(agent.limits)
  const [enabled, setEnabled] = useState(agent.enabled)
  const [formError, setFormError] = useState<string | null>(null)

  const save = useMutation({
    mutationFn: (out: Agent['output']) =>
      api.updateAgent(projectId, agent.slug, {
        name,
        description,
        goal,
        approach,
        instructions,
        learning: { reflect: reflect.trim() || null, lookback_days: lookback },
        tools,
        sources,
        skills,
        model: model.trim() || null,
        triggers,
        output: out,
        policy,
        limits,
        enabled,
      }),
    onSuccess: () => void qc.invalidateQueries(),
  })
  const del = useMutation({
    mutationFn: () => api.deleteAgent(projectId, agent.slug),
    onSuccess: () => {
      void qc.invalidateQueries()
      nav(`/p/${projectId}/agents`)
    },
  })

  function submit() {
    setFormError(null)
    let parsed: Record<string, unknown> | null = null
    if (schema.trim()) {
      try {
        parsed = JSON.parse(schema) as Record<string, unknown>
      } catch (e) {
        setFormError(`The output schema is not valid JSON: ${(e as Error).message}`)
        return
      }
    }
    save.mutate({ findings, schema: parsed })
  }

  const playbooks = files.data?.filter((f) => f.kind === 'playbook') ?? []
  const toggle = (list: string[], v: string) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v])
  const webhookUrl = project.data ? `${window.location.origin}/api/hooks/${project.data.slug}/${agent.slug}?token=${project.data.webhook_token}` : ''

  return (
    <form
      className="grid gap-6 lg:grid-cols-3"
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
    >
      <div className="space-y-6 lg:col-span-2">
        <Card className="space-y-4 p-5">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Name">
              <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} required />
            </Field>
            <Field label="Description">
              <input className={inputCls} value={description} onChange={(e) => setDescription(e.target.value)} />
            </Field>
          </div>
          <Field label="Goal" hint="What you care about: the outcome, what matters most (in order), what you don't need, what good looks like. Only you change it.">
            <textarea className={cx(inputCls, 'min-h-[22vh] font-mono text-[13px] leading-relaxed')} value={goal} onChange={(e) => setGoal(e.target.value)} />
          </Field>
          <Field
            label="Approach"
            hint="How it goes about the goal, step by step: what to check, where, in which order, which exceptions. Start with how you would do it; the agent improves it from your feedback, within the policy below."
          >
            <textarea className={cx(inputCls, 'min-h-[28vh] font-mono text-[13px] leading-relaxed')} value={approach} onChange={(e) => setApproach(e.target.value)} />
          </Field>
          <Field label="Notes (optional)" hint="Anything else: background, who reads the output, tone.">
            <textarea className={cx(inputCls, 'font-mono text-[13px] leading-relaxed')} rows={instructions ? 6 : 2} value={instructions} onChange={(e) => setInstructions(e.target.value)} />
          </Field>
        </Card>

        <Card className="space-y-3 p-5">
          <h3 className="text-sm font-semibold">Output</h3>
          <p className="text-xs text-stone-500">Every agent writes a markdown document that can embed live panels. Optionally also:</p>
          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" className="mt-1" checked={findings} onChange={(e) => setFindings(e.target.checked)} />
            <span>
              <span className="font-medium">Findings</span> — a list of issues, each with a stable key, tracked across runs as new / ongoing / resolved, with feedback.
            </span>
          </label>
          <Field label="Structured data (JSON schema, optional)" hint="If set, the agent must also return data matching this schema — for other agents or systems to consume.">
            <textarea
              className={cx(inputCls, 'font-mono text-xs')}
              rows={schema ? 8 : 2}
              value={schema}
              onChange={(e) => setSchema(e.target.value)}
              placeholder='{"type": "object", "required": ["at_risk"], "properties": {"at_risk": {"type": "array"}}}'
            />
          </Field>
        </Card>

        <Card className="space-y-3 p-5">
          <h3 className="text-sm font-semibold">What it may change on its own</h3>
          <p className="text-xs text-stone-500">
            Agents propose changes to workspace files. Choose per kind whether you review them, whether they apply when this agent's tests still pass, or
            whether they apply directly. Every change is versioned and can be undone. Its goal, removing files, and widening its own permissions always
            wait for you.
          </p>
          <div className="grid gap-2 sm:grid-cols-2">
            {POLICY_KINDS.map((k) => (
              <label key={k.key} className="flex items-center justify-between gap-2 text-sm">
                <span>{k.label}</span>
                <select className={cx(inputCls, 'w-48')} value={policy[k.key]} onChange={(e) => setPolicy({ ...policy, [k.key]: e.target.value as Autonomy })}>
                  {AUTONOMY.map((a) => (
                    <option key={a.key} value={a.key}>
                      {a.label}
                    </option>
                  ))}
                </select>
              </label>
            ))}
          </div>
        </Card>
      </div>

      <div className="space-y-6">
        <Card className="space-y-3 p-5">
          <h3 className="text-sm font-semibold">Tools</h3>
          {TOOL_GROUPS.map((t) => (
            <label key={t.key} className="flex items-start gap-2 text-sm">
              <input type="checkbox" className="mt-1" checked={tools.includes(t.key)} onChange={() => setTools(toggle(tools, t.key))} />
              <span>
                <span className="font-medium">{t.label}</span>
                <span className="block text-xs text-stone-500">{t.hint}</span>
              </span>
            </label>
          ))}
        </Card>

        <Card className="space-y-2 p-5">
          <h3 className="text-sm font-semibold">Sources</h3>
          <p className="text-xs text-stone-500">None selected means all sources of the project. Per-tool permissions are set on the Sources page.</p>
          {catalog.data?.map((c) => (
            <label key={c.name} className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={sources.includes(c.name)} onChange={() => setSources(toggle(sources, c.name))} />
              <span className="font-mono">{c.name}</span>
              <span className="truncate text-xs text-stone-500">{c.tools.length} tools</span>
            </label>
          ))}
        </Card>

        <Card className="space-y-2 p-5">
          <h3 className="text-sm font-semibold">Skills</h3>
          <p className="text-xs text-stone-500">Playbooks loaded into the instructions on every run. It can read the others when it needs them.</p>
          {playbooks.map((f) => (
            <label key={f.path} className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={skills.includes(f.path)} onChange={() => setSkills(toggle(skills, f.path))} />
              <span className="truncate" title={f.summary}>
                {f.title}
              </span>
            </label>
          ))}
          <Link to={`/p/${projectId}/workspace`} className="block text-xs text-sky-700 hover:underline">
            Write a playbook →
          </Link>
        </Card>

        <Card className="space-y-3 p-5">
          <h3 className="text-sm font-semibold">Triggers</h3>
          <p className="text-xs text-stone-500">You can always run it by hand.</p>
          {triggers.map((t, i) => (
            <div key={i} className="space-y-2 rounded-lg border border-stone-200 p-3">
              <div className="flex items-center justify-between">
                <span className="text-sm font-medium capitalize">{t.type === 'agent' ? 'After another agent' : t.type}</span>
                <button type="button" className="text-stone-400 hover:text-critical" aria-label="Remove trigger" onClick={() => setTriggers(triggers.filter((_, j) => j !== i))}>
                  <Icon name="trash" className="size-3.5" />
                </button>
              </div>
              {t.type === 'schedule' ? (
                <Field label="Cron" hint="minute hour day month weekday, in UTC — e.g. 0 7 * * 1-5 is weekdays at 07:00 UTC">
                  <input className={cx(inputCls, 'font-mono')} value={t.cron ?? ''} onChange={(e) => setTriggers(triggers.map((x, j) => (j === i ? { ...x, cron: e.target.value } : x)))} />
                </Field>
              ) : null}
              {t.type === 'agent' ? (
                <>
                  <Field label="After">
                    <select className={inputCls} value={t.agent ?? ''} onChange={(e) => setTriggers(triggers.map((x, j) => (j === i ? { ...x, agent: e.target.value } : x)))}>
                      <option value="">choose an agent</option>
                      {agents.data?.agents
                        .filter((x) => x.slug !== agent.slug)
                        .map((x) => (
                          <option key={x.slug} value={x.slug}>
                            {x.name}
                          </option>
                        ))}
                    </select>
                  </Field>
                  <Field label="Only when it reports a finding labelled" hint="Empty: after every successful run.">
                    <input className={inputCls} value={t.when ?? ''} placeholder="e.g. critical" onChange={(e) => setTriggers(triggers.map((x, j) => (j === i ? { ...x, when: e.target.value || null } : x)))} />
                  </Field>
                </>
              ) : null}
              {t.type === 'webhook' ? (
                <div className="text-xs text-stone-600">
                  POST to
                  <code className="mt-1 block rounded bg-stone-100 p-2 font-mono break-all">{webhookUrl}</code>
                  The request body is passed to the agent as input.
                </div>
              ) : null}
            </div>
          ))}
          <div className="flex flex-wrap gap-1">
            <Button size="sm" type="button" icon="clock" onClick={() => setTriggers([...triggers, { type: 'schedule', cron: '0 7 * * 1-5' }])}>
              Schedule
            </Button>
            <Button size="sm" type="button" icon="bolt" onClick={() => setTriggers([...triggers, { type: 'webhook' }])}>
              Webhook
            </Button>
            <Button size="sm" type="button" icon="bot" onClick={() => setTriggers([...triggers, { type: 'agent', agent: '' }])}>
              After agent
            </Button>
          </div>
        </Card>

        <Card className="space-y-3 p-5">
          <h3 className="text-sm font-semibold">Reflection</h3>
          <p className="text-xs text-stone-500">
            The agent reviews its recent runs and your feedback, then improves its approach and memory. You can also reflect by hand from the agent page.
          </p>
          <Field label="Schedule (cron, UTC)" hint="Empty: only on demand. e.g. 0 5 * * 1 is Mondays at 05:00 UTC.">
            <input className={cx(inputCls, 'font-mono')} value={reflect} placeholder="0 5 * * 1" onChange={(e) => setReflect(e.target.value)} />
          </Field>
          <Field label="First reflection looks back (days)" hint="Later reflections look at what happened since the previous one.">
            <input type="number" className={inputCls} min={1} max={90} value={lookback} onChange={(e) => setLookback(Number(e.target.value))} />
          </Field>
        </Card>

        <Card className="space-y-3 p-5">
          <h3 className="text-sm font-semibold">Model & limits</h3>
          <Field label="Model" hint={`Empty: the project default (${sys.data?.default_model ?? '…'}).`}>
            <input className={cx(inputCls, 'font-mono')} list="models" value={model} onChange={(e) => setModel(e.target.value)} placeholder={sys.data?.default_model} />
            <datalist id="models">
              {sys.data?.model_suggestions.map((m) => (
                <option key={m} value={m} />
              ))}
            </datalist>
          </Field>
          <div className="grid grid-cols-3 gap-2">
            <Field label="Requests">
              <input type="number" className={inputCls} value={limits.requests} min={1} onChange={(e) => setLimits({ ...limits, requests: Number(e.target.value) })} />
            </Field>
            <Field label="Tool calls">
              <input type="number" className={inputCls} value={limits.tool_calls} min={1} onChange={(e) => setLimits({ ...limits, tool_calls: Number(e.target.value) })} />
            </Field>
            <Field label="Minutes">
              <input type="number" className={inputCls} value={limits.minutes} min={1} onChange={(e) => setLimits({ ...limits, minutes: Number(e.target.value) })} />
            </Field>
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} /> Enabled (triggers fire)
          </label>
        </Card>

        <div className="sticky bottom-4 space-y-2 rounded-xl border border-stone-200 bg-white/95 p-3 shadow-lg backdrop-blur">
          <ErrorNote error={formError ?? save.error ?? del.error} />
          <div className="flex items-center justify-between gap-2">
            <Link to={`/p/${projectId}/workspace?path=${encodeURIComponent(agent.path)}`} className="text-xs text-stone-500 hover:underline">
              Edit the raw file
            </Link>
            <div className="flex items-center gap-2">
              {save.isSuccess ? <span className="text-xs text-good-ink">Saved</span> : null}
              <Button type="button" variant="ghost" icon="trash" aria-label="Delete agent" onClick={() => confirm(`Delete ${agent.name}? You can restore the file from history.`) && del.mutate()} />
              <Button type="submit" variant="primary" loading={save.isPending}>
                Save
              </Button>
            </div>
          </div>
        </div>
      </div>
    </form>
  )
}
