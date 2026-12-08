import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api, type Insight, type RunBrief } from '../api'
import { FlowForm } from '../components/flowForm'
import { ReportView } from '../components/report'
import { AskDrawer, RunButton, RunProgress } from '../components/runs'
import { Button, Card, EmptyState, ErrorNote, Field, HealthBadge, Loading, PageHeader, RunStatusBadge } from '../ui'
import { cx, duration, inputCls, relTime } from '../lib'
import { useProjectId } from '../hooks'

type Tab = 'report' | 'history' | 'train' | 'settings'

export function FlowPage() {
  const pid = useProjectId()
  const fid = Number(useParams().fid)
  const [params, setParams] = useSearchParams()
  const tab = (params.get('tab') as Tab | null) ?? 'report'
  const flow = useQuery({ queryKey: ['flow', fid], queryFn: () => api.flow(fid) })
  const runs = useQuery({
    queryKey: ['flowRuns', fid],
    queryFn: () => api.flowRuns(fid),
    refetchInterval: (q) => (q.state.data?.some((r) => r.status === 'queued' || r.status === 'running') ? 2000 : false),
  })

  if (flow.isLoading) return <Loading />
  if (flow.error) return <ErrorNote error={flow.error} />
  const f = flow.data!
  const active = runs.data?.find((r) => r.status === 'queued' || r.status === 'running')
  const tabs: { id: Tab; label: string }[] = [
    { id: 'report', label: 'Latest briefing' },
    { id: 'history', label: 'History' },
    { id: 'train', label: 'Train' },
    { id: 'settings', label: 'Settings' },
  ]

  return (
    <div>
      <PageHeader
        title={f.name}
        subtitle={
          <span>
            {f.description || 'No description'} · {f.schedule ? `cron ${f.schedule}` : 'manual'}
            {f.next_run_at ? ` · next run ${relTime(f.next_run_at)}` : ''} · <span className="font-mono">{f.effective_model}</span>
          </span>
        }
        actions={active ? null : <RunButton flowId={f.id} onStarted={() => setParams({ tab: 'report' })} />}
      />
      <div className="mb-6 flex gap-1 border-b border-stone-200">
        {tabs.map((t) => (
          <button
            key={t.id}
            onClick={() => setParams({ tab: t.id })}
            className={cx(
              '-mb-px border-b-2 px-3 py-2 text-sm font-medium',
              tab === t.id ? 'border-stone-900 text-stone-900' : 'border-transparent text-stone-500 hover:text-stone-800',
            )}
          >
            {t.label}
          </button>
        ))}
      </div>
      {active && tab !== 'settings' ? (
        <div className="mb-6">
          <RunProgress runId={active.id} />
        </div>
      ) : null}
      {tab === 'report' ? <LatestReport projectId={pid} flowId={f.id} runs={runs.data ?? []} /> : null}
      {tab === 'history' ? <RunHistory projectId={pid} runs={runs.data ?? []} /> : null}
      {tab === 'train' ? <TrainTab projectId={pid} flowId={f.id} runs={runs.data ?? []} busy={!!active} /> : null}
      {tab === 'settings' ? <SettingsTab projectId={pid} flowId={f.id} /> : null}
    </div>
  )
}

function LatestReport({ projectId, flowId, runs }: { projectId: number; flowId: number; runs: RunBrief[] }) {
  const latest = runs.find((r) => r.kind === 'check' && r.status === 'succeeded')
  const lastFailed = runs.find((r) => r.kind === 'check')?.status === 'failed' ? runs.find((r) => r.kind === 'check') : undefined
  const run = useQuery({ queryKey: ['run', latest?.id], queryFn: () => api.run(latest!.id), enabled: !!latest })
  const [ask, setAsk] = useState<Insight | null | undefined>(undefined)
  if (!latest)
    return (
      <EmptyState icon="play" title="No briefing yet" action={<RunButton flowId={flowId} />}>
        Run the flow to get the first briefing.
      </EmptyState>
    )
  if (!run.data) return <Loading />
  return (
    <div>
      {lastFailed ? (
        <div className="mb-4">
          <ErrorNote error={`The latest run failed (${relTime(lastFailed.created_at)}): ${lastFailed.error ?? 'unknown error'}. Showing the last successful briefing.`} />
        </div>
      ) : null}
      <div className="mb-3 flex justify-end">
        <Button size="sm" icon="chat" onClick={() => setAsk(null)}>
          Ask about this briefing
        </Button>
      </div>
      <ReportView run={run.data} onAsk={(i) => setAsk(i)} />
      <AskDrawer projectId={projectId} runId={latest.id} flowId={flowId} insight={ask ?? null} open={ask !== undefined} onClose={() => setAsk(undefined)} />
    </div>
  )
}

export function RunTable({ projectId, runs, showFlow }: { projectId: number; runs: RunBrief[]; showFlow?: boolean }) {
  if (!runs.length) return <EmptyState icon="pulse" title="No runs yet" />
  return (
    <Card className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="border-b border-stone-200 bg-stone-50 text-xs text-stone-500">
          <tr>
            <th className="px-4 py-2 font-medium">Run</th>
            {showFlow ? <th className="px-4 py-2 font-medium">Flow</th> : null}
            <th className="px-4 py-2 font-medium">Status</th>
            <th className="px-4 py-2 font-medium">Result</th>
            <th className="px-4 py-2 text-right font-medium">Duration</th>
            <th className="px-4 py-2 text-right font-medium">Tokens</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-stone-100">
          {runs.map((r) => (
            <tr key={r.id} className="hover:bg-stone-50">
              <td className="px-4 py-2.5 whitespace-nowrap">
                <Link to={`/p/${projectId}/runs/${r.id}`} className="font-medium hover:underline">
                  #{r.id}
                </Link>{' '}
                <span className="text-xs text-stone-500">
                  {r.kind} · {r.trigger} · {relTime(r.created_at)}
                </span>
              </td>
              {showFlow ? <td className="px-4 py-2.5">{r.flow_name}</td> : null}
              <td className="px-4 py-2.5">
                <RunStatusBadge status={r.status} />
              </td>
              <td className="max-w-md px-4 py-2.5">
                <div className="flex items-center gap-2">
                  {r.health ? <HealthBadge health={r.health} size="sm" /> : null}
                  <span className="truncate text-stone-600" title={r.error ?? r.headline ?? ''}>
                    {r.error ?? r.headline ?? '—'}
                  </span>
                </div>
              </td>
              <td className="px-4 py-2.5 text-right tabular-nums text-stone-500">{duration(r.started_at, r.finished_at)}</td>
              <td className="px-4 py-2.5 text-right tabular-nums text-stone-500">
                {r.usage.input_tokens !== undefined ? `${((r.usage.input_tokens + (r.usage.output_tokens ?? 0)) / 1000).toFixed(1)}k` : '—'}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  )
}

function RunHistory({ projectId, runs }: { projectId: number; runs: RunBrief[] }) {
  const checks = runs.filter((r) => r.kind === 'check')
  const ok = checks.filter((r) => r.status === 'succeeded').length
  return (
    <div className="space-y-4">
      {checks.length ? (
        <div className="flex flex-wrap gap-6 text-sm text-stone-600">
          <span>
            <strong className="text-stone-900">{checks.length}</strong> checks
          </span>
          <span>
            <strong className="text-stone-900">{Math.round((ok / checks.length) * 100)}%</strong> succeeded
          </span>
          <HealthStrip runs={checks} />
        </div>
      ) : null}
      <RunTable projectId={projectId} runs={runs} />
    </div>
  )
}

/** Health of the last checks, oldest → newest. */
function HealthStrip({ runs }: { runs: RunBrief[] }) {
  const items = [...runs].slice(0, 20).reverse()
  const color = { good: 'bg-good', watch: 'bg-warning', critical: 'bg-critical', unknown: 'bg-stone-300' } as const
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className="text-xs text-stone-500">recent health</span>
      <span className="inline-flex gap-0.5">
        {items.map((r) => (
          <span
            key={r.id}
            title={`#${r.id} ${r.status === 'failed' ? 'failed' : (r.health ?? '')} · ${relTime(r.created_at)}`}
            className={cx('h-4 w-2 rounded-sm', r.status === 'failed' ? 'bg-stone-800' : color[r.health ?? 'unknown'])}
          />
        ))}
      </span>
    </span>
  )
}

function TrainTab({ projectId, flowId, runs, busy }: { projectId: number; flowId: number; runs: RunBrief[]; busy: boolean }) {
  const [guidance, setGuidance] = useState('')
  const trainings = runs.filter((r) => r.kind === 'training')
  return (
    <div className="grid gap-6 lg:grid-cols-5">
      <Card className="p-6 lg:col-span-3">
        <h2 className="font-semibold">Teach this flow what normal looks like</h2>
        <p className="mt-1 text-sm text-stone-600">
          In a training run the agent explores the sources instead of reporting: it learns baselines, customer profiles and how the
          systems relate, and proposes notes for the shared knowledge base. Nothing is saved until you review it.
        </p>
        <div className="mt-4">
          <Field label="Focus (optional)" hint="e.g. “Learn which customers have seasonal usage” or “Document what each support priority means”.">
            <textarea className={inputCls} rows={3} value={guidance} onChange={(e) => setGuidance(e.target.value)} />
          </Field>
        </div>
        <div className="mt-4 flex items-center justify-between gap-3">
          <Link to={`/p/${projectId}/knowledge?tab=review`} className="text-sm text-sky-700 hover:underline">
            Review proposed knowledge →
          </Link>
          {busy ? <span className="text-sm text-stone-500">A run is in progress…</span> : <RunButton flowId={flowId} kind="training" guidance={guidance} label="Start training run" />}
        </div>
      </Card>
      <Card className="p-6 lg:col-span-2">
        <h3 className="text-sm font-semibold">Other ways it learns</h3>
        <ul className="mt-2 space-y-2 text-sm text-stone-600">
          <li>👍/👎 and notes on insights become knowledge proposals.</li>
          <li>In drill-down conversations, tell the analyst what to remember.</li>
          <li>Edit the knowledge base directly — it is plain markdown.</li>
        </ul>
        {trainings.length ? (
          <div className="mt-4 border-t border-stone-100 pt-4">
            <h3 className="mb-2 text-sm font-semibold">Training runs</h3>
            <ul className="space-y-2">
              {trainings.map((r) => (
                <li key={r.id} className="text-sm">
                  <Link to={`/p/${projectId}/runs/${r.id}`} className="hover:underline">
                    #{r.id}
                  </Link>{' '}
                  <RunStatusBadge status={r.status} /> <span className="text-xs text-stone-500">{relTime(r.created_at)}</span>
                  {r.headline ? <p className="text-xs text-stone-600">{r.headline}</p> : null}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </Card>
    </div>
  )
}

function SettingsTab({ projectId, flowId }: { projectId: number; flowId: number }) {
  const qc = useQueryClient()
  const nav = useNavigate()
  const flow = useQuery({ queryKey: ['flow', flowId], queryFn: () => api.flow(flowId) })
  const del = useMutation({
    mutationFn: () => api.deleteFlow(flowId),
    onSuccess: () => {
      void qc.invalidateQueries()
      nav(`/p/${projectId}/flows`)
    },
  })
  const [saved, setSaved] = useState(false)
  if (!flow.data) return <Loading />
  return (
    <div className="space-y-6">
      <Card className="p-6">
        <FlowForm projectId={projectId} flow={flow.data} onSaved={() => setSaved(true)} />
        {saved ? <p className="mt-2 text-right text-sm text-good-ink">Saved.</p> : null}
      </Card>
      <Card className="flex items-center justify-between gap-4 p-6">
        <div>
          <h3 className="font-semibold">Delete flow</h3>
          <p className="text-sm text-stone-600">Removes the flow and its run history. The knowledge base is kept.</p>
        </div>
        <Button variant="danger" icon="trash" loading={del.isPending} onClick={() => confirm('Delete this flow and its history?') && del.mutate()}>
          Delete
        </Button>
      </Card>
    </div>
  )
}
