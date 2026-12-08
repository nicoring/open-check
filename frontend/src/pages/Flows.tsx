import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../api'
import { FlowForm } from '../components/flowForm'
import { RunButton } from '../components/runs'
import { Button, Card, EmptyState, ErrorNote, HealthBadge, Loading, Modal, PageHeader, RunStatusBadge } from '../ui'
import { relTime } from '../lib'
import { useProjectId } from '../hooks'

export function FlowsPage() {
  const pid = useProjectId()
  const nav = useNavigate()
  const flows = useQuery({ queryKey: ['flows', pid], queryFn: () => api.flows(pid) })
  const [creating, setCreating] = useState(false)

  return (
    <div>
      <PageHeader
        title="Flows"
        subtitle="Recurring checks. Each flow is an agent with a brief, a set of sources and a schedule. All flows share the project knowledge base."
        actions={
          <Button variant="primary" icon="plus" onClick={() => setCreating(true)}>
            New flow
          </Button>
        }
      />
      {flows.isLoading ? (
        <Loading />
      ) : flows.error ? (
        <ErrorNote error={flows.error} />
      ) : flows.data?.length === 0 ? (
        <EmptyState icon="flow" title="No flows yet" action={<Button variant="primary" onClick={() => setCreating(true)}>Create your first flow</Button>}>
          Describe a check you do by hand today — like going through each customer's dashboards every morning.
        </EmptyState>
      ) : (
        <div className="space-y-3">
          {flows.data?.map((f) => (
            <Card key={f.id} className="flex flex-wrap items-center gap-4 p-5">
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <Link to={`/p/${pid}/flows/${f.id}`} className="font-semibold hover:underline">
                    {f.name}
                  </Link>
                  {!f.enabled ? <span className="rounded bg-stone-100 px-1.5 text-xs text-stone-500">disabled</span> : null}
                  {f.last_check?.health ? <HealthBadge health={f.last_check.health} size="sm" /> : null}
                </div>
                <p className="mt-0.5 line-clamp-1 text-sm text-stone-600">{f.last_check?.headline ?? f.description}</p>
                <div className="mt-1 flex flex-wrap gap-x-3 text-xs text-stone-500">
                  <span>{f.schedule ? `cron ${f.schedule}` : 'manual'}</span>
                  {f.next_run_at ? <span>next {relTime(f.next_run_at)}</span> : null}
                  <span className="font-mono">{f.effective_model}</span>
                  {f.last_run ? (
                    <span className="inline-flex items-center gap-1">
                      last <RunStatusBadge status={f.last_run.status} /> {relTime(f.last_run.created_at)}
                    </span>
                  ) : null}
                </div>
              </div>
              <RunButton flowId={f.id} variant="secondary" />
            </Card>
          ))}
        </div>
      )}
      <Modal open={creating} onClose={() => setCreating(false)} title="New flow">
        <FlowForm projectId={pid} onSaved={(f) => nav(`/p/${pid}/flows/${f.id}?tab=train`)} />
      </Modal>
    </div>
  )
}
