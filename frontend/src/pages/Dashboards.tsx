import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { stringify } from 'yaml'
import { api } from '../api'
import { Button, Card, EmptyState, ErrorNote, Field, Icon, Loading, Modal, PageHeader } from '../ui'
import { inputCls, slugify } from '../lib'
import { useProjectId } from '../hooks'

const VIZ_ICON: Record<string, string> = { timeseries: '📈', bar: '📊', stat: '#', table: '▦', status: '●', text: '¶' }

export function DashboardsPage() {
  const pid = useProjectId()
  const dashboards = useQuery({ queryKey: ['dashboards', pid], queryFn: () => api.dashboards(pid) })
  const [creating, setCreating] = useState(false)
  return (
    <div>
      <PageHeader
        title="Dashboards"
        subtitle="Panels of queries against your sources — tool calls or Python across several sources — with variables. You and agents run them; agents can embed panels in their output and propose new dashboards."
        actions={
          <Button variant="primary" icon="plus" onClick={() => setCreating(true)}>
            New dashboard
          </Button>
        }
      />
      {dashboards.isLoading ? <Loading /> : <ErrorNote error={dashboards.error} />}
      {dashboards.data?.length === 0 ? (
        <EmptyState icon="grid" title="No dashboards yet" action={<Button variant="primary" onClick={() => setCreating(true)}>Create one</Button>}>
          Start empty and add panels with the query editor, or ask an agent with the dashboards tool to propose one.
        </EmptyState>
      ) : null}
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {dashboards.data?.map((d) => (
          <Link key={d.slug} to={`/p/${pid}/dashboards/${d.slug}`}>
            <Card className="h-full p-5 transition-shadow hover:shadow-md">
              <div className="flex items-center gap-2">
                <Icon name="grid" className="size-4 text-stone-400" />
                <h2 className="font-semibold">{d.title}</h2>
              </div>
              <p className="mt-1 line-clamp-2 text-sm text-stone-600">{d.description}</p>
              <div className="mt-3 flex flex-wrap gap-1 text-xs text-stone-500">
                {d.panels.slice(0, 8).map((p, i) => (
                  <span key={i} className="rounded bg-stone-100 px-1.5 py-0.5" title={p.viz}>
                    <span aria-hidden="true">{VIZ_ICON[p.viz] ?? '·'}</span> {p.title || p.viz}
                  </span>
                ))}
              </div>
              {d.variables.length ? <div className="mt-2 text-xs text-stone-400">variables: {d.variables.map((v) => v.name).join(', ')}</div> : null}
            </Card>
          </Link>
        ))}
      </div>
      {creating ? <NewDashboardModal projectId={pid} onClose={() => setCreating(false)} /> : null}
    </div>
  )
}

function NewDashboardModal({ projectId, onClose }: { projectId: number; onClose: () => void }) {
  const qc = useQueryClient()
  const nav = useNavigate()
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const m = useMutation({
    mutationFn: () => {
      const slug = slugify(title) || 'dashboard'
      return api.saveFile(projectId, `dashboards/${slug}.yaml`, stringify({ title, description, variables: [], panels: [] }), 'created').then(() => slug)
    },
    onSuccess: (slug) => {
      void qc.invalidateQueries()
      nav(`/p/${projectId}/dashboards/${slug}?edit=new`)
    },
  })
  return (
    <Modal open onClose={onClose} title="New dashboard">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault()
          m.mutate()
        }}
      >
        <Field label="Title">
          <input className={inputCls} value={title} onChange={(e) => setTitle(e.target.value)} required autoFocus />
        </Field>
        <Field label="Description">
          <input className={inputCls} value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>
        <ErrorNote error={m.error} />
        <div className="flex justify-end">
          <Button type="submit" variant="primary" loading={m.isPending}>
            Create
          </Button>
        </div>
      </form>
    </Modal>
  )
}
