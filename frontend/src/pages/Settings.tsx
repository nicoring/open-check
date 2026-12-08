import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, type Project } from '../api'
import { Button, Card, ErrorNote, Field, Loading, PageHeader } from '../ui'
import { inputCls } from '../lib'
import { useProjectId } from '../hooks'

export function SettingsPage() {
  const pid = useProjectId()
  const project = useQuery({ queryKey: ['project', pid], queryFn: () => api.project(pid) })
  if (project.isLoading || !project.data) return <Loading />
  return <SettingsForm key={project.data.id} project={project.data} />
}

function SettingsForm({ project }: { project: Project }) {
  const pid = project.id
  const qc = useQueryClient()
  const nav = useNavigate()
  const [name, setName] = useState(project.name)
  const [description, setDescription] = useState(project.description)
  const [autoApply, setAutoApply] = useState(project.auto_apply_learnings)
  const save = useMutation({
    mutationFn: () => api.updateProject(pid, { name, description, auto_apply_learnings: autoApply }),
    onSuccess: () => void qc.invalidateQueries(),
  })
  const del = useMutation({
    mutationFn: () => api.deleteProject(pid),
    onSuccess: () => {
      void qc.invalidateQueries()
      nav('/')
    },
  })
  return (
    <div className="max-w-2xl">
      <PageHeader title="Project settings" />
      <Card className="p-6">
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault()
            save.mutate()
          }}
        >
          <Field label="Name">
            <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} required />
          </Field>
          <Field label="Description" hint="Given to every agent in this project as context.">
            <textarea className={inputCls} rows={4} value={description} onChange={(e) => setDescription(e.target.value)} />
          </Field>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={autoApply} onChange={(e) => setAutoApply(e.target.checked)} />
            Apply agent learnings to the knowledge base without review
          </label>
          <ErrorNote error={save.error} />
          <div className="flex items-center justify-end gap-3">
            {save.isSuccess ? <span className="text-sm text-good-ink">Saved.</span> : null}
            <Button type="submit" variant="primary" loading={save.isPending}>
              Save
            </Button>
          </div>
        </form>
      </Card>
      <Card className="mt-6 flex items-center justify-between gap-4 p-6">
        <div>
          <h3 className="font-semibold">Delete project</h3>
          <p className="text-sm text-stone-600">Deletes flows, runs and conversations. Wiki files stay on disk.</p>
        </div>
        <Button variant="danger" loading={del.isPending} onClick={() => confirm('Delete this project permanently?') && del.mutate()}>
          Delete
        </Button>
      </Card>
    </div>
  )
}
