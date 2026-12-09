import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from '../api'
import { RunList } from '../components/runs'
import { Card, Loading, PageHeader, SectionTitle } from '../ui'
import { inputCls } from '../lib'
import { useProjectId } from '../hooks'
import { RevisionList } from './Knowledge'

export function ActivityPage() {
  const pid = useProjectId()
  const [agent, setAgent] = useState('')
  const [evals, setEvals] = useState(false)
  const agents = useQuery({ queryKey: ['agents', pid], queryFn: () => api.agents(pid) })
  const runs = useQuery({
    queryKey: ['runs', pid, agent, evals],
    queryFn: () => api.runs(pid, { agent: agent || undefined, include_evals: evals, limit: 200 }),
    refetchInterval: (q) => (q.state.data?.some((r) => r.status === 'running' || r.status === 'queued') ? 2000 : 15_000),
  })
  const history = useQuery({ queryKey: ['history', pid, 'all'], queryFn: () => api.history(pid) })
  return (
    <div>
      <PageHeader title="Activity" subtitle="Every run of every agent, and every change to the workspace." />
      <div className="grid gap-8 lg:grid-cols-5">
        <section className="lg:col-span-3">
          <SectionTitle
            action={
              <span className="flex items-center gap-3">
                <label className="flex items-center gap-1.5 text-xs text-stone-600">
                  <input type="checkbox" checked={evals} onChange={(e) => setEvals(e.target.checked)} /> test runs
                </label>
                <select className={inputCls + ' w-48 py-1 text-xs'} value={agent} onChange={(e) => setAgent(e.target.value)}>
                  <option value="">All agents</option>
                  {agents.data?.agents.map((a) => (
                    <option key={a.slug} value={a.slug}>
                      {a.name}
                    </option>
                  ))}
                </select>
              </span>
            }
          >
            Runs
          </SectionTitle>
          {runs.isLoading ? <Loading /> : <RunList runs={runs.data ?? []} showAgent />}
        </section>
        <section className="lg:col-span-2">
          <SectionTitle>Workspace changes</SectionTitle>
          <Card className="p-4">{history.isLoading ? <Loading /> : <RevisionList revisions={(history.data ?? []).slice(0, 50)} showPath />}</Card>
        </section>
      </div>
    </div>
  )
}
