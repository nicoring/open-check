import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../api'
import { Button, Card, EmptyState, ErrorNote, Field, Loading, Modal } from '../ui'
import { DemoBanner } from './Layout'
import { inputCls, relTime } from '../lib'

export function ProjectsPage() {
  const qc = useQueryClient()
  const nav = useNavigate()
  const projects = useQuery({ queryKey: ['projects'], queryFn: api.projects })
  const [creating, setCreating] = useState(false)
  const demo = useMutation({
    mutationFn: api.createDemo,
    onSuccess: (p) => {
      void qc.invalidateQueries()
      nav(`/p/${p.id}`)
    },
  })

  return (
    <div className="min-h-full">
      <DemoBanner />
      <div className="mx-auto max-w-5xl px-6 py-12">
        <div className="mb-10 flex flex-wrap items-end justify-between gap-4">
          <div>
            <div className="mb-2 flex items-center gap-2">
              <img src="/favicon.svg" alt="" className="size-7" />
              <span className="text-lg font-semibold tracking-tight">open-checker</span>
            </div>
            <h1 className="text-3xl font-semibold tracking-tight">Agents for your data, built from simple blocks.</h1>
            <p className="mt-2 max-w-2xl text-stone-600">
              Connect sources, build dashboards, and define agents as plain files — instructions, playbooks, rules and tests. They check, explore and
              report; you steer them with comments and corrections, and decide what they may change on their own.
            </p>
          </div>
          <div className="flex gap-2">
            <Button onClick={() => demo.mutate()} loading={demo.isPending} icon="sparkle">
              Load demo project
            </Button>
            <Button variant="primary" icon="plus" onClick={() => setCreating(true)}>
              New project
            </Button>
          </div>
        </div>
        <ErrorNote error={demo.error} />
        {projects.isLoading ? (
          <Loading />
        ) : projects.error ? (
          <ErrorNote error={projects.error} />
        ) : projects.data?.length === 0 ? (
          <EmptyState
            icon="sparkle"
            title="No projects yet"
            action={
              <Button variant="primary" icon="sparkle" onClick={() => demo.mutate()} loading={demo.isPending}>
                Explore the demo project
              </Button>
            }
          >
            The demo is a fictional B2B SaaS with six customers across five systems — with agents, dashboards and tests set up, and a few problems
            planted that only show up when you combine the sources.
          </EmptyState>
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            {projects.data?.map((p) => (
              <Link key={p.id} to={`/p/${p.id}`}>
                <Card className="h-full p-5 transition-shadow hover:shadow-md">
                  <div className="mb-2 flex items-start justify-between gap-3">
                    <h2 className="text-lg font-semibold">{p.name}</h2>
                    {p.open_findings ? <span className="rounded-full bg-stone-100 px-2 py-0.5 text-xs text-stone-600">{p.open_findings} open findings</span> : null}
                  </div>
                  <p className="line-clamp-2 text-sm text-stone-600">{p.description || 'No description.'}</p>
                  <div className="mt-4 flex flex-wrap gap-x-4 gap-y-1 text-xs text-stone-500">
                    <span>{p.agent_count} agents</span>
                    <span>{p.connector_count} sources</span>
                    {p.last_run_at ? <span>last run {relTime(p.last_run_at)}</span> : null}
                    {p.pending_reviews ? <span className="font-medium text-sky-700">{p.pending_reviews} to review</span> : null}
                  </div>
                </Card>
              </Link>
            ))}
          </div>
        )}
      </div>
      <NewProjectModal open={creating} onClose={() => setCreating(false)} />
    </div>
  )
}

function NewProjectModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const qc = useQueryClient()
  const nav = useNavigate()
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const m = useMutation({
    mutationFn: () => api.createProject({ name, description }),
    onSuccess: (p) => {
      void qc.invalidateQueries()
      onClose()
      nav(`/p/${p.id}/sources`)
    },
  })
  return (
    <Modal open={open} onClose={onClose} title="New project">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault()
          m.mutate()
        }}
      >
        <Field label="Name">
          <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} autoFocus required placeholder="e.g. Checkout product" />
        </Field>
        <Field label="What is this about?" hint="Context for the agents: the product, the customers, what matters. You can refine it later in the workspace.">
          <textarea className={inputCls} rows={4} value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>
        <ErrorNote error={m.error} />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" loading={m.isPending}>
            Create and connect sources
          </Button>
        </div>
      </form>
    </Modal>
  )
}
