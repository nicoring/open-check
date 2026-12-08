import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type Insight } from '../api'
import { InsightCard } from '../components/insights'
import { AskDrawer, RunButton } from '../components/runs'
import { Button, Card, EmptyState, ErrorNote, HealthBadge, Icon, Loading, PageHeader, SectionTitle, Spinner } from '../ui'
import { relTime } from '../lib'
import { useProjectId } from '../hooks'

export function BriefingPage() {
  const pid = useProjectId()
  const briefing = useQuery({
    queryKey: ['briefing', pid],
    queryFn: () => api.briefing(pid),
    refetchInterval: (q) => (q.state.data?.flows.some((f) => f.running) ? 2000 : false),
  })
  const [today] = useState(() => new Date().toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' }))
  const [ask, setAsk] = useState<{ insight: Insight | null; runId?: number; flowId?: number } | null>(null)

  if (briefing.isLoading) return <Loading />
  if (briefing.error) return <ErrorNote error={briefing.error} />
  const b = briefing.data!
  const flowName = Object.fromEntries(b.flows.map((f) => [f.flow.id, f.flow.name]))
  const runByFlow = Object.fromEntries(b.flows.map((f) => [f.flow.id, f.run?.id]))
  const anyRun = b.flows.some((f) => f.run)

  return (
    <div>
      <PageHeader
        title={b.project.name}
        subtitle={`Briefing for ${today}`}
        actions={
          <>
            {anyRun ? <HealthBadge health={b.health} size="lg" /> : null}
            <Button icon="chat" onClick={() => setAsk({ insight: null })}>
              Ask the analyst
            </Button>
          </>
        }
      />

      {b.flows.length === 0 ? (
        <EmptyState
          icon="flow"
          title="No flows yet"
          action={
            <Link to={`/p/${pid}/flows`}>
              <Button variant="primary" icon="plus">
                Create a flow
              </Button>
            </Link>
          }
        >
          A flow is a recurring check — e.g. “daily customer health” — that an agent runs across your sources.
        </EmptyState>
      ) : !anyRun ? (
        <EmptyState icon="play" title="No briefing yet" action={<RunButton flowId={b.flows[0].flow.id} label={`Run “${b.flows[0].flow.name}” now`} />}>
          Run a flow to get your first briefing. Tip: run <em>Train</em> on a flow first so the agent learns your baselines.
        </EmptyState>
      ) : (
        <div className="space-y-8">
          {b.pending_proposals ? (
            <Link to={`/p/${pid}/knowledge?tab=review`} className="block">
              <div className="flex items-center gap-3 rounded-xl border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-950 hover:bg-sky-100">
                <Icon name="book" className="size-4" />
                <span className="flex-1">
                  The agents learned <strong>{b.pending_proposals}</strong> thing{b.pending_proposals === 1 ? '' : 's'} worth remembering. Review
                  them so future checks get smarter.
                </span>
                <Icon name="arrowRight" className="size-4" />
              </div>
            </Link>
          ) : null}

          <section>
            <SectionTitle>Top of mind</SectionTitle>
            {b.top_insights.length ? (
              <div className="space-y-3">
                {b.top_insights.map((i, idx) => (
                  <InsightCard
                    key={i.id}
                    insight={i}
                    flowName={b.flows.length > 1 ? flowName[i.flow_id] : undefined}
                    defaultOpen={idx === 0}
                    onAsk={(ins) => setAsk({ insight: ins, runId: runByFlow[ins.flow_id], flowId: ins.flow_id })}
                  />
                ))}
              </div>
            ) : (
              <Card className="flex items-center gap-3 p-5 text-sm text-stone-600">
                <Icon name="check" className="size-5 text-good" /> Nothing needs your attention right now.
              </Card>
            )}
          </section>

          <section>
            <SectionTitle>Flows</SectionTitle>
            <div className="grid gap-3 md:grid-cols-2">
              {b.flows.map(({ flow, run, running, insights }) => (
                <Card key={flow.id} className="flex flex-col p-5">
                  <div className="mb-2 flex items-start justify-between gap-3">
                    <Link to={`/p/${pid}/flows/${flow.id}`} className="font-semibold hover:underline">
                      {flow.name}
                    </Link>
                    {run?.health ? <HealthBadge health={run.health} size="sm" /> : null}
                  </div>
                  <p className="flex-1 text-sm text-stone-600">{run?.headline ?? 'Not run yet.'}</p>
                  <div className="mt-4 flex items-center justify-between gap-2 text-xs text-stone-500">
                    <span className="flex items-center gap-1.5">
                      {running ? (
                        <>
                          <Spinner className="size-3" /> running…
                        </>
                      ) : run ? (
                        `${insights.filter((i) => i.state !== 'resolved').length} open · ${relTime(run.finished_at)}`
                      ) : (
                        'never run'
                      )}
                      {flow.next_run_at ? ` · next ${relTime(flow.next_run_at)}` : ''}
                    </span>
                    {!running ? <RunButton flowId={flow.id} size="sm" variant="secondary" /> : null}
                  </div>
                </Card>
              ))}
            </div>
          </section>
        </div>
      )}
      <AskDrawer
        projectId={pid}
        insight={ask?.insight ?? null}
        runId={ask?.runId}
        flowId={ask?.flowId}
        open={ask !== null}
        onClose={() => setAsk(null)}
      />
    </div>
  )
}
