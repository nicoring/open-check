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
  const save = useMutation({
    mutationFn: () => api.updateProject(pid, { name, description }),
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
          <ErrorNote error={save.error} />
          <div className="flex items-center justify-end gap-3">
            {save.isSuccess ? <span className="text-sm text-good-ink">Saved.</span> : null}
            <Button type="submit" variant="primary" loading={save.isPending}>
              Save
            </Button>
          </div>
        </form>
      </Card>
      <Card className="mt-6 space-y-2 p-6">
        <h3 className="font-semibold">Webhooks</h3>
        <p className="text-sm text-stone-600">
          Agents with a webhook trigger start when something POSTs to their URL; the request body becomes the run’s input. Give each agent the trigger in its
          settings.
        </p>
        <code className="block rounded bg-stone-100 p-2 font-mono text-xs break-all">
          {window.location.origin}/api/hooks/{project.slug}/&lt;agent&gt;?token={project.webhook_token}
        </code>
        <p className="text-xs text-stone-500">Anyone with the token can start these agents. Treat it like a password.</p>
      </Card>
      <Card className="mt-6 flex items-center justify-between gap-4 p-6">
        <div>
          <h3 className="font-semibold">Delete project</h3>
          <p className="text-sm text-stone-600">Deletes the project with its agents, runs, conversations and workspace files.</p>
        </div>
        <Button variant="danger" loading={del.isPending} onClick={() => confirm('Delete this project permanently?') && del.mutate()}>
          Delete
        </Button>
      </Card>
    </div>
  )
}
