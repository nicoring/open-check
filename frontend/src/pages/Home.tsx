import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type Agent, type Finding, type RunDetail } from '../api'
import { DocumentView } from '../components/document'
import { FindingCard } from '../components/findings'
import { AskDrawer, RunButton, RunProgress } from '../components/runs'
import { Button, Card, EmptyState, ErrorNote, Icon, LabelChip, Loading, PageHeader, RunStatusBadge, SectionTitle } from '../ui'
import { findingRank, relTime } from '../lib'
import { useProjectId } from '../hooks'

export function HomePage() {
  const pid = useProjectId()
  const home = useQuery({ queryKey: ['home', pid], queryFn: () => api.home(pid), refetchInterval: (q) => (q.state.data?.running.length ? 2000 : 30_000) })
  const [asking, setAsking] = useState<{ finding: Finding | null; agent?: string; runId?: number } | null>(null)
  const [showAll, setShowAll] = useState(false)
  if (home.isLoading) return <Loading />
  if (home.error) return <ErrorNote error={home.error} />
  const h = home.data!
  const agentName = Object.fromEntries(h.agents.map((a) => [a.agent.slug, a.agent.name]))
  const findings = [...h.findings].sort((a, b) => findingRank(a) - findingRank(b))
  const shown = showAll ? findings : findings.slice(0, 5)
  const lead = h.agents.find((a) => a.run?.status === 'succeeded' && a.agent.output.findings) ?? h.agents.find((a) => a.run?.status === 'succeeded')

  return (
    <div>
      <PageHeader title={h.project.name} subtitle={h.project.description || undefined} />

      {h.pending_reviews || h.pending_actions ? (
        <Link to={`/p/${pid}/review`} className="mb-6 flex items-center gap-3 rounded-xl border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-950 hover:bg-sky-100">
          <Icon name="inbox" className="size-4" />
          <span className="flex-1">
            {h.pending_reviews ? `${h.pending_reviews} proposed change${h.pending_reviews === 1 ? '' : 's'} to review` : ''}
            {h.pending_reviews && h.pending_actions ? ' · ' : ''}
            {h.pending_actions ? `${h.pending_actions} action${h.pending_actions === 1 ? '' : 's'} waiting for approval` : ''}
          </span>
          <Icon name="arrowRight" className="size-4" />
        </Link>
      ) : null}

      {h.running.length ? (
        <div className="mb-6 space-y-3">
          {h.running.map((r) => (
            <RunProgress key={r.id} runId={r.id} compact />
          ))}
        </div>
      ) : null}

      {h.agents.length === 0 ? (
        <EmptyState
          icon="bot"
          title="No agents yet"
          action={
            <Link to={`/p/${pid}/build`}>
              <Button variant="primary" icon="sparkle">
                Build one with AI
              </Button>
            </Link>
          }
        >
          Describe what you want to keep an eye on. The assistant connects the data and drafts an agent with your goal and an approach to get there.
          Its results show up here.
        </EmptyState>
      ) : (
        <div className="grid gap-8 lg:grid-cols-3">
          <div className="space-y-8 lg:col-span-2">
            <section>
              <SectionTitle>Needs attention</SectionTitle>
              {findings.length === 0 ? (
                <Card className="p-5 text-sm text-stone-600">No open findings. {h.agents.some((a) => a.run) ? 'All agents report nothing that needs you.' : 'Run an agent to get started.'}</Card>
              ) : (
                <div className="space-y-3">
                  {shown.map((f, i) => (
                    <FindingCard
                      key={f.id}
                      finding={f}
                      projectId={pid}
                      agentName={agentName[f.agent]}
                      defaultOpen={i === 0}
                      onAsk={(x) => setAsking({ finding: x, agent: x.agent, runId: x.run_id })}
                    />
                  ))}
                  {findings.length > 5 ? (
                    <button className="text-sm text-stone-600 hover:underline" onClick={() => setShowAll((v) => !v)}>
                      {showAll ? 'Show fewer' : `Show all ${findings.length} findings`}
                    </button>
                  ) : null}
                </div>
              )}
            </section>
            {lead?.run ? <LatestOutput agent={lead.agent} run={lead.run} /> : null}
          </div>
          <aside className="space-y-3">
            <SectionTitle
              action={
                <Link to={`/p/${pid}/agents`} className="text-xs text-stone-500 hover:underline">
                  All agents
                </Link>
              }
            >
              Agents
            </SectionTitle>
            {h.agents.map(({ agent, run }) => (
              <AgentTile key={agent.slug} agent={agent} run={run} projectId={pid} />
            ))}
          </aside>
        </div>
      )}
      {asking ? (
        <AskDrawer projectId={pid} agent={asking.agent} runId={asking.runId} finding={asking.finding} open onClose={() => setAsking(null)} />
      ) : null}
    </div>
  )
}

function LatestOutput({ agent, run }: { agent: Agent; run: RunDetail }) {
  return (
    <section>
      <SectionTitle
        action={
          <Link to={`/p/${run.project_id}/runs/${run.id}`} className="text-xs text-stone-500 hover:underline">
            Open run #{run.id}
          </Link>
        }
      >
        Latest from {agent.name} · {relTime(run.finished_at ?? run.created_at)}
      </SectionTitle>
      <Card className="p-6">{run.document ? <DocumentView document={run.document} panels={run.panels} /> : <p className="text-sm text-stone-500">No document.</p>}</Card>
    </section>
  )
}

function AgentTile({ agent, run, projectId }: { agent: Agent; run: RunDetail | null; projectId: number }) {
  const triggers = agent.triggers.map((t) => (t.type === 'schedule' ? 'scheduled' : t.type === 'webhook' ? 'webhook' : `after ${t.agent}`))
  return (
    <Card className="p-4">
      <div className="flex items-start justify-between gap-2">
        <Link to={`/p/${projectId}/agents/${agent.slug}`} className="min-w-0">
          <div className="truncate font-medium text-stone-900 hover:underline">{agent.name}</div>
          <div className="truncate text-xs text-stone-500">{agent.description || agent.slug}</div>
        </Link>
        <RunButton projectId={projectId} agent={agent.slug} size="sm" variant="secondary" label="Run" />
      </div>
      {run ? (
        <Link to={`/p/${projectId}/runs/${run.id}`} className="mt-3 block rounded-lg bg-stone-50 p-2.5 text-xs hover:bg-stone-100">
          <div className="mb-1 flex items-center gap-2">
            <RunStatusBadge status={run.status} />
            <span className="text-stone-500">{relTime(run.finished_at ?? run.created_at)}</span>
          </div>
          <div className="line-clamp-2 text-stone-700">{run.summary ?? run.error ?? '…'}</div>
          {Object.keys(run.labels).length ? (
            <div className="mt-1.5 flex flex-wrap gap-1">
              {Object.entries(run.labels).map(([l, n]) => (
                <span key={l} className="inline-flex items-center gap-1">
                  <LabelChip label={l} />
                  <span className="text-stone-500 tabular-nums">{n}</span>
                </span>
              ))}
            </div>
          ) : null}
        </Link>
      ) : (
        <p className="mt-3 text-xs text-stone-500">Never run.</p>
      )}
      <div className="mt-2 flex flex-wrap gap-x-3 text-xs text-stone-400">
        {!agent.enabled ? <span className="text-warning-ink">disabled</span> : null}
        {triggers.length ? <span>{triggers.join(' · ')}</span> : <span>manual only</span>}
        {agent.next_run_at ? <span>next {relTime(agent.next_run_at)}</span> : null}
      </div>
    </Card>
  )
}
