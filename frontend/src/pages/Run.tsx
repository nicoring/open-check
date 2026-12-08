import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api, type Insight } from '../api'
import { ProposalCard } from '../components/proposals'
import { ReportView } from '../components/report'
import { AskDrawer, RunProgress } from '../components/runs'
import { Trace } from '../components/trace'
import { Card, ErrorNote, Loading, PageHeader, RunStatusBadge, SectionTitle } from '../ui'
import { compact, duration, relTime } from '../lib'
import { useProjectId } from '../hooks'

export function RunPage() {
  const pid = useProjectId()
  const rid = Number(useParams().rid)
  const run = useQuery({
    queryKey: ['run', rid],
    queryFn: () => api.run(rid),
    refetchInterval: (q) => (q.state.data && ['succeeded', 'failed'].includes(q.state.data.status) ? false : 1000),
  })
  const [ask, setAsk] = useState<Insight | null | undefined>(undefined)
  if (run.isLoading) return <Loading />
  if (run.error) return <ErrorNote error={run.error} />
  const r = run.data!
  const active = r.status === 'queued' || r.status === 'running'
  return (
    <div>
      <PageHeader
        title={
          <span className="flex items-center gap-3">
            Run #{r.id} <RunStatusBadge status={r.status} />
          </span>
        }
        subtitle={
          <span>
            <Link to={`/p/${pid}/flows/${r.flow_id}`} className="hover:underline">
              {r.flow_name}
            </Link>{' '}
            · {r.kind} · {r.trigger} · {relTime(r.created_at)} · <span className="font-mono">{r.model}</span>
          </span>
        }
      />
      <div className="mb-6 grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[
          ['Duration', duration(r.started_at, r.finished_at)],
          ['Model requests', compact(r.usage.requests)],
          ['Data calls', String(r.events.filter((e) => e.type === 'tool').length)],
          ['Tokens in / out', `${compact(r.usage.input_tokens)} / ${compact(r.usage.output_tokens)}`],
        ].map(([k, v]) => (
          <Card key={k} className="p-4">
            <div className="text-xs text-stone-500">{k}</div>
            <div className="mt-1 text-lg font-semibold tabular-nums">{v}</div>
          </Card>
        ))}
      </div>
      {r.guidance ? (
        <Card className="mb-6 p-4 text-sm">
          <span className="font-medium">Run guidance: </span>
          {r.guidance}
        </Card>
      ) : null}
      {active ? (
        <RunProgress runId={r.id} />
      ) : (
        <div className="grid gap-8 xl:grid-cols-3">
          <div className="space-y-8 xl:col-span-2">
            {r.error ? <ErrorNote error={r.error} /> : null}
            {r.report ? <ReportView run={r} onAsk={(i) => setAsk(i)} /> : null}
            {r.training ? (
              <Card className="p-6">
                <h2 className="text-lg font-semibold">Training result</h2>
                <p className="mt-2 text-stone-700">{r.training.summary}</p>
                {r.training.open_questions.length ? (
                  <div className="mt-4">
                    <h3 className="text-sm font-semibold">Open questions for you</h3>
                    <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-stone-700">
                      {r.training.open_questions.map((q) => (
                        <li key={q}>{q}</li>
                      ))}
                    </ul>
                    <p className="mt-2 text-xs text-stone-500">Answer them by editing the knowledge base.</p>
                  </div>
                ) : null}
              </Card>
            ) : null}
            {r.proposals.length ? (
              <section>
                <SectionTitle>Knowledge proposed by this run</SectionTitle>
                <div className="space-y-3">
                  {r.proposals.map((p) => (
                    <ProposalCard key={p.id} proposal={p} />
                  ))}
                </div>
              </section>
            ) : null}
          </div>
          <div>
            <SectionTitle>Trace</SectionTitle>
            <Card className="p-4">
              <Trace steps={r.events} />
            </Card>
          </div>
        </div>
      )}
      <AskDrawer projectId={pid} runId={r.id} flowId={r.flow_id} insight={ask ?? null} open={ask !== undefined} onClose={() => setAsk(undefined)} />
    </div>
  )
}
