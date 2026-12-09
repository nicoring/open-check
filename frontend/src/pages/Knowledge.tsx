import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, type FileInfo, type FileKind, type Revision } from '../api'
import { CommentForm } from '../components/comments'
import { Diff } from '../components/proposals'
import { Button, Card, EmptyState, ErrorNote, Field, Icon, Loading, Markdown, Modal, PageHeader } from '../ui'
import { cx, inputCls, relTime } from '../lib'
import { useProjectId } from '../hooks'

const KIND_INFO: Record<FileKind, { label: string; plural: string; folder: string; hint: string; template: (name: string) => string }> = {
  fact: {
    label: 'Fact',
    plural: 'Facts',
    folder: '',
    hint: 'What is true about your product, customers and systems. Every agent reads these.',
    template: (n) => `# ${n}\n\n`,
  },
  playbook: {
    label: 'Playbook',
    plural: 'Playbooks',
    folder: 'playbooks/',
    hint: 'How to do something. Agents load the playbooks listed as their skills, and can read the others.',
    template: (n) => `# ${n}\n\n1. \n`,
  },
  rule: {
    label: 'Rule',
    plural: 'Rules',
    folder: 'rules/',
    hint: 'Short, binding instructions, optionally for some agents only and with an expiry date.',
    template: (n) => `---\napplies_to: all\n# expires: 2027-01-31\n---\n${n}\n`,
  },
  agent: {
    label: 'Agent',
    plural: 'Agents',
    folder: 'agents/',
    hint: 'Agent definitions: front matter for settings, the body is the instructions.',
    template: (n) => `---\nname: ${n}\ntools: [sources, code, knowledge]\n---\nDescribe what this agent does and for whom.\n`,
  },
  dashboard: {
    label: 'Dashboard',
    plural: 'Dashboards',
    folder: 'dashboards/',
    hint: 'Panels of queries and visualizations, with variables. People and agents run them.',
    template: (n) => `title: ${n}\nvariables: []\npanels: []\n`,
  },
  query: {
    label: 'Saved query',
    plural: 'Saved queries',
    folder: 'queries/',
    hint: 'Reusable queries that panels reference with {ref: name}.',
    template: (n) => `title: ${n}\nquery:\n  code: |\n    1 + 1\n`,
  },
  eval: {
    label: 'Test case',
    plural: 'Test cases',
    folder: 'evals/',
    hint: 'Expectations for an agent, replayed against recorded data. Folder = agent.',
    template: (n) => `title: ${n}\nexpect:\n  - mentions: something\n`,
  },
}

const KIND_ORDER: FileKind[] = ['fact', 'playbook', 'rule', 'agent', 'dashboard', 'query', 'eval']

type Tab = 'files' | 'history'

export function KnowledgePage() {
  const pid = useProjectId()
  const [params, setParams] = useSearchParams()
  const tab = (params.get('tab') as Tab | null) ?? 'files'
  return (
    <div>
      <PageHeader
        title="Workspace"
        subtitle={
          <>
            Everything the agents know and are: plain files you and they edit. Agents propose changes, you review them in{' '}
            <Link className="text-sky-700 hover:underline" to={`/p/${pid}/review`}>
              Review
            </Link>
            . Every change is versioned and can be undone.
          </>
        }
      />
      <div className="mb-6 flex gap-1 border-b border-stone-200">
        {(['files', 'history'] as const).map((t) => (
          <button
            key={t}
            onClick={() => setParams({ tab: t })}
            className={cx('-mb-px border-b-2 px-3 py-2 text-sm font-medium capitalize', tab === t ? 'border-stone-900 text-stone-900' : 'border-transparent text-stone-500 hover:text-stone-800')}
          >
            {t === 'history' ? 'All changes' : 'Files'}
          </button>
        ))}
      </div>
      {tab === 'files' ? <FilesTab projectId={pid} selected={params.get('path')} onSelect={(path) => setParams({ path })} /> : <HistoryTab projectId={pid} />}
    </div>
  )
}

function FilesTab({ projectId, selected, onSelect }: { projectId: number; selected: string | null; onSelect: (p: string) => void }) {
  const files = useQuery({ queryKey: ['files', projectId], queryFn: () => api.files(projectId) })
  const [creating, setCreating] = useState<FileKind | null>(null)
  const [filter, setFilter] = useState('')
  if (files.isLoading) return <Loading />
  if (files.error) return <ErrorNote error={files.error} />
  const list = (files.data ?? []).filter((f) => !filter || `${f.path} ${f.title}`.toLowerCase().includes(filter.toLowerCase()))
  const current = selected ?? list.find((f) => f.kind === 'fact')?.path ?? list[0]?.path ?? null
  return (
    <div className="grid gap-6 lg:grid-cols-4">
      <div className="lg:col-span-1">
        <input className={cx(inputCls, 'mb-3')} placeholder="Filter files…" value={filter} onChange={(e) => setFilter(e.target.value)} />
        {KIND_ORDER.map((kind) => {
          const items = list.filter((f) => f.kind === kind)
          return (
            <div key={kind} className="mb-4">
              <div className="mb-1 flex items-center justify-between px-2">
                <span className="text-xs font-semibold tracking-wider text-stone-500 uppercase" title={KIND_INFO[kind].hint}>
                  {KIND_INFO[kind].plural}
                </span>
                <button className="text-stone-400 hover:text-stone-800" title={`New ${KIND_INFO[kind].label.toLowerCase()}`} onClick={() => setCreating(kind)}>
                  <Icon name="plus" className="size-3.5" />
                </button>
              </div>
              {items.length === 0 ? <div className="px-2 text-xs text-stone-400">none</div> : null}
              {items.map((f) => (
                <FileButton key={f.path} f={f} active={f.path === current} onClick={() => onSelect(f.path)} />
              ))}
            </div>
          )
        })}
      </div>
      <div className="lg:col-span-3">
        {current ? (
          <FileView key={current} projectId={projectId} path={current} onDeleted={() => onSelect('')} />
        ) : (
          <EmptyState icon="book" title="No files yet" action={<Button variant="primary" onClick={() => setCreating('fact')}>Write the first fact</Button>}>
            Start with an overview of your product and what matters.
          </EmptyState>
        )}
      </div>
      {creating ? (
        <NewFileModal
          projectId={projectId}
          kind={creating}
          onClose={() => setCreating(null)}
          onCreated={(p) => {
            setCreating(null)
            onSelect(p)
          }}
        />
      ) : null}
    </div>
  )
}

function FileButton({ f, active, onClick }: { f: FileInfo; active: boolean; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      title={f.path}
      className={cx('flex w-full items-center gap-1.5 truncate rounded-md px-2 py-1.5 text-left text-sm hover:bg-white', active && 'bg-white font-medium shadow-xs ring-1 ring-stone-200')}
    >
      {f.error ? <Icon name="alert" className="size-3.5 shrink-0 text-critical" /> : null}
      <span className="truncate">{f.kind === 'eval' ? `${f.path.split('/')[1]} / ${f.title}` : f.title}</span>
    </button>
  )
}

const isYaml = (path: string) => /\.ya?ml$/.test(path)

export function FileView({ projectId, path, onDeleted }: { projectId: number; path: string; onDeleted: () => void }) {
  const qc = useQueryClient()
  const file = useQuery({ queryKey: ['file', projectId, path], queryFn: () => api.file(projectId, path) })
  const history = useQuery({ queryKey: ['history', projectId, path], queryFn: () => api.history(projectId, path) })
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState('')
  const [reason, setReason] = useState('')
  const [preview, setPreview] = useState(false)
  const [panel, setPanel] = useState<'none' | 'history' | 'comment'>('none')
  const save = useMutation({
    mutationFn: () => api.saveFile(projectId, path, draft, reason),
    onSuccess: () => {
      setEditing(false)
      setReason('')
      void qc.invalidateQueries()
    },
  })
  const del = useMutation({
    mutationFn: () => api.deleteFile(projectId, path),
    onSuccess: () => {
      void qc.invalidateQueries()
      onDeleted()
    },
  })
  if (file.isLoading) return <Loading />
  if (file.error) return <ErrorNote error={file.error} />
  const f = file.data!
  const raw = isYaml(path) || f.kind === 'agent' || f.kind === 'rule'
  const link =
    f.kind === 'agent'
      ? `/p/${projectId}/agents/${path.slice(7, -3)}`
      : f.kind === 'dashboard'
        ? `/p/${projectId}/dashboards/${path.split('/').pop()!.replace(/\.ya?ml$/, '')}`
        : f.kind === 'eval'
          ? `/p/${projectId}/evals`
          : null
  return (
    <Card className="p-6">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-stone-100 pb-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span className="rounded bg-stone-100 px-1.5 py-0.5 text-[11px] font-medium text-stone-600">{KIND_INFO[f.kind].label}</span>
            <span className="truncate font-mono text-xs text-stone-500">{f.path}</span>
          </div>
          <div className="mt-0.5 text-xs text-stone-400">updated {relTime(f.updated_at)}</div>
        </div>
        <div className="flex flex-wrap gap-1">
          {editing ? (
            <>
              {!raw ? (
                <Button size="sm" variant="ghost" onClick={() => setPreview((v) => !v)}>
                  {preview ? 'Edit' : 'Preview'}
                </Button>
              ) : null}
              <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>
                Cancel
              </Button>
              <Button size="sm" variant="primary" loading={save.isPending} onClick={() => save.mutate()}>
                Save
              </Button>
            </>
          ) : (
            <>
              {link ? (
                <Link to={link}>
                  <Button size="sm" variant="ghost" icon="arrowRight">
                    Open
                  </Button>
                </Link>
              ) : null}
              <Button size="sm" variant="ghost" icon="comment" onClick={() => setPanel(panel === 'comment' ? 'none' : 'comment')}>
                Comment
              </Button>
              <Button size="sm" variant="ghost" icon="history" onClick={() => setPanel(panel === 'history' ? 'none' : 'history')}>
                History ({history.data?.length ?? 0})
              </Button>
              <Button
                size="sm"
                icon="edit"
                onClick={() => {
                  setDraft(f.content)
                  setPreview(false)
                  setEditing(true)
                }}
              >
                Edit
              </Button>
              <Button size="sm" variant="ghost" icon="trash" aria-label="Delete file" onClick={() => confirm(`Delete ${f.path}? You can restore it from History.`) && del.mutate()} />
            </>
          )}
        </div>
      </div>
      {f.error ? (
        <div className="mb-3">
          <ErrorNote error={`This file is invalid and is ignored until fixed: ${f.error}`} />
        </div>
      ) : null}
      <ErrorNote error={save.error ?? del.error} />
      {panel === 'comment' && !editing ? (
        <div className="mb-4 rounded-lg border border-stone-200 bg-stone-50 p-3">
          <CommentForm target={{ projectId, type: 'page', id: path }} onDone={() => setPanel('none')} />
        </div>
      ) : null}
      {editing && !preview ? (
        <div className="space-y-2">
          <textarea
            className={cx(inputCls, 'min-h-[50vh] font-mono text-[13px] leading-relaxed')}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            autoFocus
            spellCheck={!raw}
          />
          <input className={inputCls} placeholder="Why this change? (optional, shown in history)" value={reason} onChange={(e) => setReason(e.target.value)} />
        </div>
      ) : raw ? (
        <pre className="overflow-auto rounded-lg bg-stone-50 p-4 text-[13px] leading-relaxed whitespace-pre-wrap text-stone-800">{editing ? draft : f.content}</pre>
      ) : (
        <Markdown>{editing ? draft : f.content}</Markdown>
      )}
      {panel === 'history' && !editing ? (
        <div className="mt-6 border-t border-stone-100 pt-4">
          <RevisionList revisions={history.data ?? []} />
        </div>
      ) : null}
    </Card>
  )
}

export function RevisionList({ revisions, showPath }: { revisions: Revision[]; showPath?: boolean }) {
  const qc = useQueryClient()
  const [open, setOpen] = useState<number | null>(null)
  const revert = useMutation({ mutationFn: (id: number) => api.revert(id), onSuccess: () => void qc.invalidateQueries() })
  if (!revisions.length) return <p className="text-sm text-stone-500">No changes recorded yet.</p>
  return (
    <ul className="divide-y divide-stone-100">
      {revisions.map((r) => (
        <li key={r.id} className="py-2">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <button className="flex min-w-0 flex-1 items-center gap-2 text-left" onClick={() => setOpen(open === r.id ? null : r.id)}>
              <Icon name="chevron" className={cx('size-3 text-stone-400', open === r.id && 'rotate-90')} />
              <span className={cx('rounded px-1.5 py-0.5 text-[11px] font-semibold', r.author.startsWith('agent') ? 'bg-violet-100 text-violet-800' : 'bg-stone-100 text-stone-700')}>
                {r.author}
              </span>
              {showPath ? <span className="font-mono text-xs">{r.path}</span> : null}
              <span className="truncate text-stone-600">{r.content === null ? 'deleted' : r.previous === null ? 'created' : r.reason || 'edited'}</span>
            </button>
            <span className="text-xs text-stone-400">{relTime(r.created_at)}</span>
            <Button size="sm" variant="ghost" icon="history" loading={revert.isPending && revert.variables === r.id} onClick={() => revert.mutate(r.id)} title="Undo this change">
              Undo
            </Button>
          </div>
          {open === r.id ? (
            <div className="mt-2">
              <Diff before={r.previous} after={r.content ?? ''} />
            </div>
          ) : null}
        </li>
      ))}
      {revert.error ? <ErrorNote error={revert.error} /> : null}
    </ul>
  )
}

function HistoryTab({ projectId }: { projectId: number }) {
  const history = useQuery({ queryKey: ['history', projectId, 'all'], queryFn: () => api.history(projectId) })
  if (history.isLoading) return <Loading />
  return (
    <Card className="p-5">
      <RevisionList revisions={history.data ?? []} showPath />
    </Card>
  )
}

function NewFileModal({ projectId, kind, onClose, onCreated }: { projectId: number; kind: FileKind; onClose: () => void; onCreated: (path: string) => void }) {
  const qc = useQueryClient()
  const info = KIND_INFO[kind]
  const ext = kind === 'dashboard' || kind === 'query' || kind === 'eval' ? '.yaml' : '.md'
  const [name, setName] = useState('')
  const [path, setPath] = useState(info.folder + (kind === 'eval' ? 'agent-slug/' : ''))
  const m = useMutation({
    mutationFn: () => {
      const full = path.endsWith(ext) ? path : path + ext
      return api.saveFile(projectId, full, info.template(name || 'Untitled'), 'created')
    },
    onSuccess: (f) => {
      void qc.invalidateQueries()
      onCreated(f.path)
    },
  })
  return (
    <Modal open onClose={onClose} title={`New ${info.label.toLowerCase()}`}>
      <p className="mb-4 text-sm text-stone-600">{info.hint}</p>
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault()
          m.mutate()
        }}
      >
        <Field label="Title">
          <input
            className={inputCls}
            value={name}
            autoFocus
            onChange={(e) => {
              const v = e.target.value
              setName(v)
              const slug = v.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')
              setPath((p) => p.slice(0, p.lastIndexOf('/') + 1) + slug)
            }}
          />
        </Field>
        <Field label="Path" hint={`Saved as ${path.endsWith(ext) ? path : path + ext}`}>
          <input className={cx(inputCls, 'font-mono')} value={path} onChange={(e) => setPath(e.target.value)} required />
        </Field>
        <ErrorNote error={m.error} />
        <div className="flex justify-end gap-2">
          <Button type="button" variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" loading={m.isPending}>
            Create
          </Button>
        </div>
      </form>
    </Modal>
  )
}
