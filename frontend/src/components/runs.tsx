import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import { Link } from 'react-router-dom'
import { api, type Insight } from '../api'
import { Button, Card, Drawer, ErrorNote, Spinner } from '../ui'
import { ChatPanel } from './chat'
import { Trace } from './trace'
import { duration } from '../lib'

export function RunButton({
  flowId,
  kind = 'check',
  guidance,
  label,
  variant = 'primary',
  size = 'md',
  onStarted,
}: {
  flowId: number
  kind?: 'check' | 'training'
  guidance?: string
  label?: string
  variant?: 'primary' | 'secondary'
  size?: 'sm' | 'md'
  onStarted?: (runId: number) => void
}) {
  const qc = useQueryClient()
  const m = useMutation({
    mutationFn: () => api.startRun(flowId, { kind, guidance }),
    onSuccess: (r) => {
      void qc.invalidateQueries()
      onStarted?.(r.id)
    },
  })
  return (
    <span className="inline-flex flex-col items-end gap-1">
      <Button variant={variant} size={size} icon={kind === 'training' ? 'sparkle' : 'play'} loading={m.isPending} onClick={() => m.mutate()}>
        {label ?? (kind === 'training' ? 'Train' : 'Run now')}
      </Button>
      {m.error ? <span className="text-xs text-critical-ink">{(m.error as Error).message}</span> : null}
    </span>
  )
}

/** Live progress of a run: polls the trace while it runs and refreshes everything when done. */
export function RunProgress({ runId, compact }: { runId: number; compact?: boolean }) {
  const qc = useQueryClient()
  const run = useQuery({
    queryKey: ['run', runId],
    queryFn: () => api.run(runId),
    refetchInterval: (q) => (q.state.data && ['succeeded', 'failed'].includes(q.state.data.status) ? false : 1000),
  })
  const status = run.data?.status
  const prev = useRef(status)
  useEffect(() => {
    if (prev.current && prev.current !== status && (status === 'succeeded' || status === 'failed')) void qc.invalidateQueries()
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
          {active
            ? `${r.kind === 'training' ? 'Training' : 'Checking'} — ${r.events.filter((e) => e.type === 'tool').length} data calls so far`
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
      {!compact || active ? <Trace steps={r.events.slice(-12)} live={active} /> : null}
    </Card>
  )
}

export function AskDrawer({
  projectId,
  runId,
  flowId,
  insight,
  open,
  onClose,
}: {
  projectId: number
  runId?: number
  flowId?: number
  insight: Insight | null
  open: boolean
  onClose: () => void
}) {
  const title = insight ? insight.title : 'Ask about this briefing'
  return (
    <Drawer
      open={open}
      onClose={onClose}
      title={
        <div className="min-w-0">
          <div className="text-xs font-normal text-stone-500">Drill down with the analyst</div>
          <div className="truncate">{title}</div>
        </div>
      }
    >
      <ChatPanel
        key={`${runId}-${insight?.key ?? 'all'}`}
        conversationId={null}
        anchor={{ projectId, runId, flowId, insightKey: insight?.key, title }}
        suggestions={
          insight
            ? [
                'What is going on here? Show me the data.',
                'What should we do first?',
                `FYI: this is expected — remember it for next time.`,
              ]
            : ['What changed since yesterday?', 'Which customer should I call first?']
        }
      />
    </Drawer>
  )
}
