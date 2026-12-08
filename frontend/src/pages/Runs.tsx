import { useQuery } from '@tanstack/react-query'
import { api } from '../api'
import { Card, ErrorNote, Loading, PageHeader } from '../ui'
import { RunTable } from './Flow'
import { compact } from '../lib'
import { useProjectId } from '../hooks'

export function RunsPage() {
  const pid = useProjectId()
  const runs = useQuery({
    queryKey: ['projectRuns', pid],
    queryFn: () => api.projectRuns(pid),
    refetchInterval: (q) => (q.state.data?.some((r) => r.status === 'queued' || r.status === 'running') ? 2000 : 15_000),
  })
  if (runs.isLoading) return <Loading />
  if (runs.error) return <ErrorNote error={runs.error} />
  const all = runs.data ?? []
  const done = all.filter((r) => r.status === 'succeeded' || r.status === 'failed')
  const failed = all.filter((r) => r.status === 'failed').length
  const tokens = all.reduce((a, r) => a + (r.usage.input_tokens ?? 0) + (r.usage.output_tokens ?? 0), 0)
  const durations = done
    .filter((r) => r.started_at && r.finished_at)
    .map((r) => new Date(r.finished_at!).getTime() - new Date(r.started_at!).getTime())
  const avg = durations.length ? durations.reduce((a, b) => a + b, 0) / durations.length / 1000 : 0
  return (
    <div>
      <PageHeader title="Runs" subtitle="Every agent run of this project, with its trace, cost and outcome." />
      <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[
          ['Runs (last 50)', String(all.length)],
          ['Failed', String(failed)],
          ['Avg duration', `${avg.toFixed(1)} s`],
          ['Tokens', compact(tokens)],
        ].map(([k, v]) => (
          <Card key={k} className="p-4">
            <div className="text-xs text-stone-500">{k}</div>
            <div className="mt-1 text-lg font-semibold tabular-nums">{v}</div>
          </Card>
        ))}
      </div>
      <RunTable projectId={pid} runs={all} showFlow />
    </div>
  )
}
