import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type Finding, type RunBrief } from '../api'
import { Button, Card, Drawer, ErrorNote, Icon, LabelChip, Modal, RunStatusBadge, Spinner } from '../ui'
import { ActionCard } from './actions'
import { ChatPanel } from './chat'
import { Trace } from './trace'
import { cx, duration, inputCls, relTime } from '../lib'

export function RunButton({
  projectId,
  agent,
  label = 'Run now',
  variant = 'primary',
  size = 'md',
  withInput,
  onStarted,
}: {
  projectId: number
  agent: string
  label?: string
  variant?: 'primary' | 'secondary'
  size?: 'sm' | 'md'
  withInput?: boolean
  onStarted?: (runId: number) => void
}) {
  const qc = useQueryClient()
  const [asking, setAsking] = useState(false)
  const [input, setInput] = useState('')
  const m = useMutation({
    mutationFn: (text: string) => api.startRun(projectId, agent, text),
    onSuccess: (r) => {
      setAsking(false)
      setInput('')
      void qc.invalidateQueries()
      onStarted?.(r.id)
    },
  })
  return (
    <span className="inline-flex flex-col items-end gap-1">
      <span className="inline-flex gap-1">
        <Button variant={variant} size={size} icon="play" loading={m.isPending} onClick={() => m.mutate('')}>
          {label}
        </Button>
        {withInput ? (
          <Button variant="secondary" size={size} onClick={() => setAsking(true)} title="Run with extra instructions for this run only">
            With input…
          </Button>
        ) : null}
      </span>
      {m.error ? <span className="text-xs text-critical-ink">{(m.error as Error).message}</span> : null}
      <Modal open={asking} onClose={() => setAsking(false)} title="Run with input">
        <form
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault()
            m.mutate(input)
          }}
        >
          <textarea
            className={inputCls}
            rows={4}
            autoFocus
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="e.g. Focus on accounts renewing this quarter."
          />
          <div className="flex justify-end">
            <Button type="submit" variant="primary" icon="play" loading={m.isPending}>
              Run
            </Button>
          </div>
        </form>
      </Modal>
    </span>
  )
}

/** Live progress of a run: polls the trace while it runs and refreshes everything when done. */
export function RunProgress({ runId, compact }: { runId: number; compact?: boolean }) {
  const qc = useQueryClient()
  const run = useQuery({
    queryKey: ['run', runId],
    queryFn: () => api.run(runId),
    refetchInterval: (q) => {
      const st = q.state.data?.status
      return st === 'succeeded' || st === 'failed' ? false : st === 'waiting' ? 4000 : 1000
    },
  })
  const status = run.data?.status
  const prev = useRef(status)
  useEffect(() => {
    if (prev.current && prev.current !== status && (status === 'succeeded' || status === 'failed' || status === 'waiting')) void qc.invalidateQueries()
    prev.current = status
  }, [status, qc])
  if (!run.data) return null
  const r = run.data
  const active = r.status === 'queued' || r.status === 'running'
  return (
    <Card className="p-5">
      <div className="mb-3 flex items-center justify-between gap-3">
        <div className="flex items-center gap-2 text-sm font-medium">
          {active ? <Spinner /> : null}
          {r.status === 'waiting' ? <Icon name="shield" className="size-4 text-amber-700" /> : null}
          {active
            ? `${r.agent_name} is ${r.trigger === 'reflect' ? 'reflecting on its recent work' : 'working'} — ${r.events.filter((e) => e.type === 'tool').length} data calls so far`
            : r.status === 'waiting'
              ? 'Paused: a tool call needs your approval'
              : r.status === 'failed'
                ? 'Run failed'
                : 'Run finished'}
          <span className="text-xs font-normal text-stone-500">· {duration(r.started_at, r.finished_at)}</span>
        </div>
        <Link to={`/p/${r.project_id}/runs/${r.id}`} className="text-xs text-stone-500 hover:underline">
          Run #{r.id} details
        </Link>
      </div>
      {r.error ? <ErrorNote error={r.error} /> : null}
      {r.status === 'waiting' ? (
        <div className="mb-3 space-y-2">
          {r.actions
            .filter((a) => a.status === 'pending')
            .map((a) => (
              <ActionCard key={a.id} action={a} />
            ))}
        </div>
      ) : null}
      {!compact || active ? <Trace steps={r.events.slice(-12)} live={active} /> : null}
    </Card>
  )
}

const TRIGGER_LABEL: Record<string, string> = {
  manual: 'manual',
  schedule: 'scheduled',
  webhook: 'webhook',
  agent: 'handed over',
  eval: 'test',
  reflect: 'reflection',
}

export function RunRow({ run, showAgent = true }: { run: RunBrief; showAgent?: boolean }) {
  return (
    <Link to={`/p/${run.project_id}/runs/${run.id}`} className="flex items-center gap-3 px-4 py-3 hover:bg-stone-50">
      <RunStatusBadge status={run.status} />
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-medium text-stone-900">
          {showAgent ? <span className="text-stone-500">{run.agent_name} · </span> : null}
          {run.summary ?? run.error ?? (run.status === 'succeeded' ? 'Finished' : '…')}
        </div>
        <div className="flex flex-wrap items-center gap-1.5 text-xs text-stone-500">
          <span>#{run.id}</span>
          <span>· {TRIGGER_LABEL[run.trigger] ?? run.trigger}</span>
          <span>· {relTime(run.created_at)}</span>
          {run.finished_at ? <span>· {duration(run.started_at, run.finished_at)}</span> : null}
          {run.input ? <span className="truncate">· “{run.input}”</span> : null}
        </div>
      </div>
      <div className="hidden shrink-0 items-center gap-1 sm:flex">
        {Object.entries(run.labels)
          .slice(0, 3)
          .map(([l, n]) => (
            <span key={l} className="inline-flex items-center gap-1">
              <LabelChip label={l} />
              <span className="text-xs text-stone-500 tabular-nums">{n}</span>
            </span>
          ))}
      </div>
      <Icon name="chevron" className="size-3.5 shrink-0 text-stone-300" />
    </Link>
  )
}

export function RunList({ runs, showAgent, empty = 'No runs yet.' }: { runs: RunBrief[]; showAgent?: boolean; empty?: string }) {
  if (!runs.length) return <p className="text-sm text-stone-500">{empty}</p>
  return (
    <Card className={cx('divide-y divide-stone-100 overflow-hidden')}>
      {runs.map((r) => (
        <RunRow key={r.id} run={r} showAgent={showAgent} />
      ))}
    </Card>
  )
}

export function AskDrawer({
  projectId,
  agent,
  runId,
  finding,
  open,
  onClose,
}: {
  projectId: number
  agent?: string
  runId?: number
  finding: Finding | null
  open: boolean
  onClose: () => void
}) {
  const title = finding ? finding.title : 'Ask about this run'
  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={
        <div className="min-w-0">
          <div className="text-xs font-normal text-stone-500">Ask {agent ?? 'the agent'}</div>
          <div className="truncate">{title}</div>
        </div>
      }
    >
      <ChatPanel
        key={`${runId}-${finding?.key ?? 'all'}`}
        conversationId={null}
        anchor={{ projectId, agent, runId, findingKey: finding?.key, title }}
        suggestions={
          finding
            ? ['What is going on here? Show me the data.', 'What should we do first?', 'This is expected — remember it for next time.']
            : ['What changed since the last run?', 'What should I look at first?']
        }
      />
    </Drawer>
  )
}
