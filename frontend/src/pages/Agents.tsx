import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../api'
import { RunButton } from '../components/runs'
import { Button, Card, EmptyState, ErrorNote, Field, Icon, Loading, Modal, PageHeader, RunStatusBadge } from '../ui'
import { cx, inputCls, relTime } from '../lib'
import { useProjectId } from '../hooks'
import { BUILD_SUGGESTIONS, BUILDER } from '../components/build'

/** The starting point: describe the agent, the setup assistant builds it (sources included). */
function DescribeAgent({ projectId }: { projectId: number }) {
  const nav = useNavigate()
  const qc = useQueryClient()
  const [text, setText] = useState('')
  const start = useMutation({
    mutationFn: (message: string) => api.createConversation(projectId, { agent: BUILDER, title: message.slice(0, 80), message }),
    onSuccess: (c) => {
      void qc.invalidateQueries({ queryKey: ['conversations'] })
      nav(`/p/${projectId}/build/${c.id}`)
    },
  })
  const submit = (t: string) => t.trim() && start.mutate(t.trim())
  return (
    <Card className="mb-6 p-5">
      <div className="mb-2 flex items-center gap-2 font-semibold">
        <Icon name="sparkle" className="size-4 text-sky-700" /> Describe a new agent
      </div>
      <form
        className="flex items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault()
          submit(text)
        }}
      >
        <textarea
          className={cx(inputCls, 'min-h-[64px]')}
          rows={2}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              submit(text)
            }
          }}
          placeholder="Who is it for, what do they care about, and how would they go about it? Which systems hold the data?"
        />
        <Button type="submit" variant="primary" icon="send" loading={start.isPending} disabled={!text.trim()}>
          Build
        </Button>
      </form>
      <ErrorNote error={start.error} />
      <div className="mt-3 flex flex-wrap gap-2">
        {BUILD_SUGGESTIONS.slice(0, 2).map((s) => (
          <button key={s} className="rounded-full border border-stone-200 bg-white px-3 py-1 text-xs text-stone-600 hover:bg-stone-50" onClick={() => submit(s)}>
            {s}
          </button>
        ))}
      </div>
    </Card>
  )
}

export function AgentsPage() {
  const pid = useProjectId()
  const agents = useQuery({ queryKey: ['agents', pid], queryFn: () => api.agents(pid) })
  const [creating, setCreating] = useState(false)
  return (
    <div>
      <PageHeader
        title="Agents"
        subtitle="Each agent has a goal (what you care about, set by you) and an approach (how it goes about it, step by step, which it improves from your feedback)."
        actions={
          <Button icon="plus" onClick={() => setCreating(true)}>
            From a preset
          </Button>
        }
      />
      <DescribeAgent projectId={pid} />
      {agents.isLoading ? <Loading /> : <ErrorNote error={agents.error} />}
      {Object.entries(agents.data?.invalid ?? {}).map(([path, err]) => (
        <div key={path} className="mb-3">
          <ErrorNote error={`${path} is invalid and ignored: ${err}`} />
        </div>
      ))}
      {agents.data?.agents.length === 0 ? (
        <EmptyState icon="bot" title="No agents yet" action={<Button onClick={() => setCreating(true)}>Start from a preset</Button>}>
          Describe one above, or start from a preset (a customer success manager, an explorer that learns your data, an analyst to ask) and change anything.
        </EmptyState>
      ) : null}
      <div className="grid gap-4 md:grid-cols-2">
        {agents.data?.agents.map((a) => (
          <Card key={a.slug} className="flex flex-col p-5">
            <div className="flex items-start justify-between gap-3">
              <Link to={`/p/${pid}/agents/${a.slug}`} className="min-w-0">
                <h2 className="truncate font-semibold hover:underline">{a.name}</h2>
                {a.goal ? (
                  <p className="line-clamp-2 text-sm text-stone-600">
                    <span className="font-medium text-stone-500">Goal: </span>
                    {a.goal.replace(/[#*_`]/g, '')}
                  </p>
                ) : (
                  <p className="line-clamp-2 text-sm text-stone-600">{a.description || <span className="text-stone-400">No description</span>}</p>
                )}
              </Link>
              <RunButton projectId={pid} agent={a.slug} size="sm" variant="secondary" label="Run" />
            </div>
            <div className="mt-3 flex flex-wrap gap-1">
              {a.tools.map((t) => (
                <span key={t} className="rounded bg-stone-100 px-1.5 py-0.5 text-[11px] text-stone-600">
                  {t}
                </span>
              ))}
              {a.output.findings ? <span className="rounded bg-sky-50 px-1.5 py-0.5 text-[11px] text-sky-800">findings</span> : null}
              {a.output.schema ? <span className="rounded bg-sky-50 px-1.5 py-0.5 text-[11px] text-sky-800">structured data</span> : null}
            </div>
            <div className="mt-auto flex flex-wrap items-center gap-x-3 gap-y-1 pt-4 text-xs text-stone-500">
              {a.last_run ? (
                <Link to={`/p/${pid}/runs/${a.last_run.id}`} className="inline-flex items-center gap-1.5 hover:underline">
                  <RunStatusBadge status={a.last_run.status} /> {relTime(a.last_run.created_at)}
                </Link>
              ) : (
                <span>never run</span>
              )}
              {a.triggers.map((t, i) => (
                <span key={i} className="inline-flex items-center gap-1">
                  <Icon name={t.type === 'schedule' ? 'clock' : t.type === 'webhook' ? 'bolt' : 'bot'} className="size-3" />
                  {t.type === 'schedule' ? t.cron : t.type === 'webhook' ? 'webhook' : `after ${t.agent}${t.when ? ` (${t.when})` : ''}`}
                </span>
              ))}
              {a.eval_cases ? (
                <span className="inline-flex items-center gap-1">
                  <Icon name="beaker" className="size-3" /> {a.eval_cases} tests
                </span>
              ) : null}
              <span className="font-mono">{a.effective_model}</span>
              {!a.enabled ? <span className="text-warning-ink">disabled</span> : null}
            </div>
          </Card>
        ))}
      </div>
      {creating ? <NewAgentModal projectId={pid} onClose={() => setCreating(false)} /> : null}
    </div>
  )
}

function NewAgentModal({ projectId, onClose }: { projectId: number; onClose: () => void }) {
  const qc = useQueryClient()
  const nav = useNavigate()
  const presets = useQuery({ queryKey: ['presets'], queryFn: api.presets })
  const [preset, setPreset] = useState('check')
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const m = useMutation({
    mutationFn: () => api.createAgent(projectId, { name, preset, description }),
    onSuccess: (a) => {
      void qc.invalidateQueries()
      nav(`/p/${projectId}/agents/${a.slug}?tab=configure`)
    },
  })
  return (
    <Modal open onClose={onClose} title="New agent">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault()
          m.mutate()
        }}
      >
        <div>
          <div className="mb-1 text-sm font-medium text-stone-800">Start from</div>
          <div className="grid gap-2 sm:grid-cols-2">
            {presets.data?.map((p) => (
              <button
                type="button"
                key={p.key}
                onClick={() => setPreset(p.key)}
                className={cx('rounded-lg border p-3 text-left', preset === p.key ? 'border-stone-900 ring-1 ring-stone-900' : 'border-stone-200 hover:bg-stone-50')}
              >
                <div className="text-sm font-medium">{p.label}</div>
                <div className="text-xs text-stone-500">{p.description}</div>
              </button>
            ))}
          </div>
          <p className="mt-2 text-xs text-stone-500">A preset only fills in the starting file. Everything stays editable.</p>
        </div>
        <Field label="Name">
          <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} required autoFocus placeholder="e.g. Checkout funnel watch" />
        </Field>
        <Field label="What is it for?" hint="A sentence; it becomes the description other agents and you see.">
          <input className={inputCls} value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>
        <ErrorNote error={m.error} />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" loading={m.isPending}>
            Create and configure
          </Button>
        </div>
      </form>
    </Modal>
  )
}
