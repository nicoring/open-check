import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api, type Revision, type WikiPage } from '../api'
import { Diff, ProposalCard } from '../components/proposals'
import { Button, Card, EmptyState, ErrorNote, Field, Icon, Loading, Markdown, Modal, PageHeader } from '../ui'
import { cx, inputCls, relTime } from '../lib'
import { useProjectId } from '../hooks'

type Tab = 'pages' | 'review' | 'history'

export function KnowledgePage() {
  const pid = useProjectId()
  const [params, setParams] = useSearchParams()
  const tab = (params.get('tab') as Tab | null) ?? 'pages'
  const pending = useQuery({ queryKey: ['proposals', pid, 'pending'], queryFn: () => api.proposals(pid) })
  const tabs: { id: Tab; label: string; badge?: number }[] = [
    { id: 'pages', label: 'Pages' },
    { id: 'review', label: 'Review', badge: pending.data?.length },
    { id: 'history', label: 'History' },
  ]
  return (
    <div>
      <PageHeader
        title="Knowledge"
        subtitle="The shared memory of all flows in this project: plain markdown, written by you and by the agents. Agent changes wait for your review."
      />
      <div className="mb-6 flex gap-1 border-b border-stone-200">
        {tabs.map((t) => (
          <button
            key={t.id}
            onClick={() => setParams({ tab: t.id })}
            className={cx(
              '-mb-px flex items-center gap-1.5 border-b-2 px-3 py-2 text-sm font-medium',
              tab === t.id ? 'border-stone-900 text-stone-900' : 'border-transparent text-stone-500 hover:text-stone-800',
            )}
          >
            {t.label}
            {t.badge ? <span className="rounded-full bg-sky-600 px-1.5 py-0.5 text-[10px] font-semibold text-white">{t.badge}</span> : null}
          </button>
        ))}
      </div>
      {tab === 'pages' ? <PagesTab projectId={pid} initialPath={params.get('page')} /> : null}
      {tab === 'review' ? <ReviewTab projectId={pid} /> : null}
      {tab === 'history' ? <HistoryTab projectId={pid} /> : null}
    </div>
  )
}

function groupPages(pages: WikiPage[]): [string, WikiPage[]][] {
  const groups = new Map<string, WikiPage[]>()
  for (const p of pages) {
    const folder = p.path.includes('/') ? p.path.split('/').slice(0, -1).join('/') : ''
    groups.set(folder, [...(groups.get(folder) ?? []), p])
  }
  return [...groups.entries()].sort(([a], [b]) => (a === '' ? -1 : b === '' ? 1 : a.localeCompare(b)))
}

function PagesTab({ projectId, initialPath }: { projectId: number; initialPath: string | null }) {
  const pages = useQuery({ queryKey: ['pages', projectId], queryFn: () => api.pages(projectId) })
  const [selected, setSelected] = useState<string | null>(initialPath)
  const [creating, setCreating] = useState(false)
  if (pages.isLoading) return <Loading />
  if (pages.error) return <ErrorNote error={pages.error} />
  const list = pages.data ?? []
  const current = selected ?? list[0]?.path ?? null
  return (
    <div className="grid gap-6 lg:grid-cols-4">
      <div className="lg:col-span-1">
        <Button size="sm" icon="plus" className="mb-3 w-full" onClick={() => setCreating(true)}>
          New page
        </Button>
        {groupPages(list).map(([folder, items]) => (
          <div key={folder} className="mb-3">
            {folder ? <div className="mb-1 px-2 text-xs font-semibold tracking-wider text-stone-400 uppercase">{folder}</div> : null}
            {items.map((p) => (
              <button
                key={p.path}
                onClick={() => setSelected(p.path)}
                className={cx('block w-full truncate rounded-md px-2 py-1.5 text-left text-sm hover:bg-white', p.path === current && 'bg-white font-medium shadow-xs ring-1 ring-stone-200')}
              >
                {p.title}
              </button>
            ))}
          </div>
        ))}
      </div>
      <div className="lg:col-span-3">
        {current ? (
          <PageView key={current} projectId={projectId} path={current} onDeleted={() => setSelected(null)} />
        ) : (
          <EmptyState icon="book" title="The knowledge base is empty" action={<Button variant="primary" onClick={() => setCreating(true)}>Write the first page</Button>}>
            Start with an overview of your product and what matters — or run a training run and let the agent draft it.
          </EmptyState>
        )}
      </div>
      <NewPageModal
        projectId={projectId}
        open={creating}
        onClose={() => setCreating(false)}
        onCreated={(p) => {
          setCreating(false)
          setSelected(p)
        }}
      />
    </div>
  )
}

function PageView({ projectId, path, onDeleted }: { projectId: number; path: string; onDeleted: () => void }) {
  const qc = useQueryClient()
  const page = useQuery({ queryKey: ['page', projectId, path], queryFn: () => api.page(projectId, path) })
  const history = useQuery({ queryKey: ['history', projectId, path], queryFn: () => api.history(projectId, path) })
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState('')
  const [preview, setPreview] = useState(false)
  const [showHistory, setShowHistory] = useState(false)
  const save = useMutation({
    mutationFn: () => api.savePage(projectId, { path, content: draft }),
    onSuccess: () => {
      setEditing(false)
      void qc.invalidateQueries()
    },
  })
  const del = useMutation({
    mutationFn: () => api.deletePage(projectId, path),
    onSuccess: () => {
      void qc.invalidateQueries()
      onDeleted()
    },
  })
  if (page.isLoading) return <Loading />
  if (page.error) return <ErrorNote error={page.error} />
  const p = page.data!
  return (
    <Card className="p-6">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-stone-100 pb-3">
        <div className="font-mono text-xs text-stone-500">{p.path}</div>
        <div className="flex gap-1">
          {editing ? (
            <>
              <Button size="sm" variant="ghost" onClick={() => setPreview((v) => !v)}>
                {preview ? 'Edit' : 'Preview'}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>
                Cancel
              </Button>
              <Button size="sm" variant="primary" loading={save.isPending} onClick={() => save.mutate()}>
                Save
              </Button>
            </>
          ) : (
            <>
              <Button size="sm" variant="ghost" icon="history" onClick={() => setShowHistory((v) => !v)}>
                History ({history.data?.length ?? 0})
              </Button>
              <Button
                size="sm"
                icon="edit"
                onClick={() => {
                  setDraft(p.content)
                  setPreview(false)
                  setEditing(true)
                }}
              >
                Edit
              </Button>
              <Button size="sm" variant="ghost" icon="trash" aria-label="Delete page" onClick={() => confirm(`Delete ${p.path}? You can restore it from History.`) && del.mutate()} />
            </>
          )}
        </div>
      </div>
      <ErrorNote error={save.error ?? del.error} />
      {editing && !preview ? (
        <textarea className={cx(inputCls, 'min-h-[50vh] font-mono text-[13px] leading-relaxed')} value={draft} onChange={(e) => setDraft(e.target.value)} autoFocus />
      ) : (
        <Markdown>{editing ? draft : p.content}</Markdown>
      )}
      {showHistory && !editing ? (
        <div className="mt-6 border-t border-stone-100 pt-4">
          <RevisionList revisions={history.data ?? []} />
        </div>
      ) : null}
    </Card>
  )
}

function RevisionList({ revisions }: { revisions: Revision[] }) {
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
              <span className={cx('rounded px-1.5 py-0.5 text-[11px] font-semibold', r.author === 'agent' ? 'bg-violet-100 text-violet-800' : 'bg-stone-100 text-stone-700')}>
                {r.author}
              </span>
              <span className="font-mono text-xs text-stone-600">{r.page}</span>
              <span className="truncate text-stone-600">{r.content === null ? 'deleted' : r.previous === null ? 'created' : r.reason || 'edited'}</span>
            </button>
            <span className="text-xs text-stone-400">{relTime(r.created_at)}</span>
            <Button size="sm" variant="ghost" icon="history" loading={revert.isPending && revert.variables === r.id} onClick={() => revert.mutate(r.id)} title="Restore the page as it was before this change">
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
    </ul>
  )
}

function ReviewTab({ projectId }: { projectId: number }) {
  const qc = useQueryClient()
  const pending = useQuery({ queryKey: ['proposals', projectId, 'pending'], queryFn: () => api.proposals(projectId) })
  const project = useQuery({ queryKey: ['project', projectId], queryFn: () => api.project(projectId) })
  const acceptAll = useMutation({
    mutationFn: async () => {
      for (const p of pending.data ?? []) await api.acceptProposal(p.id)
    },
    onSettled: () => void qc.invalidateQueries(),
  })
  const toggleAuto = useMutation({
    mutationFn: (v: boolean) => api.updateProject(projectId, { auto_apply_learnings: v }),
    onSuccess: () => void qc.invalidateQueries(),
  })
  if (pending.isLoading) return <Loading />
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <label className="flex items-center gap-2 text-sm text-stone-600">
          <input type="checkbox" checked={project.data?.auto_apply_learnings ?? false} onChange={(e) => toggleAuto.mutate(e.target.checked)} />
          Apply agent learnings automatically (you can still undo them in History)
        </label>
        {pending.data?.length ? (
          <Button size="sm" variant="primary" icon="check" loading={acceptAll.isPending} onClick={() => acceptAll.mutate()}>
            Accept all {pending.data.length}
          </Button>
        ) : null}
      </div>
      <ErrorNote error={acceptAll.error} />
      {pending.data?.length ? (
        pending.data.map((p) => <ProposalCard key={p.id} proposal={p} />)
      ) : (
        <EmptyState icon="check" title="Nothing to review">
          When agents learn something during training, runs or conversations — or you leave feedback on an insight — it shows up here first.
        </EmptyState>
      )}
    </div>
  )
}

function HistoryTab({ projectId }: { projectId: number }) {
  const history = useQuery({ queryKey: ['history', projectId, null], queryFn: () => api.history(projectId) })
  if (history.isLoading) return <Loading />
  return (
    <Card className="p-5">
      <RevisionList revisions={history.data ?? []} />
    </Card>
  )
}

function NewPageModal({ projectId, open, onClose, onCreated }: { projectId: number; open: boolean; onClose: () => void; onCreated: (path: string) => void }) {
  const qc = useQueryClient()
  const [path, setPath] = useState('')
  const [title, setTitle] = useState('')
  const m = useMutation({
    mutationFn: () => api.savePage(projectId, { path: path || title, content: `# ${title || path}\n\n` }),
    onSuccess: (p) => {
      void qc.invalidateQueries()
      setPath('')
      setTitle('')
      onCreated(p.path)
    },
  })
  return (
    <Modal open={open} onClose={onClose} title="New page">
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault()
          m.mutate()
        }}
      >
        <Field label="Title">
          <input className={inputCls} value={title} onChange={(e) => setTitle(e.target.value)} required autoFocus placeholder="Glossary" />
        </Field>
        <Field label="Path (optional)" hint="Use folders to organise, e.g. customers/acme. Defaults to the title.">
          <input className={cx(inputCls, 'font-mono')} value={path} onChange={(e) => setPath(e.target.value)} placeholder="glossary" />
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
