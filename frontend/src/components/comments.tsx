import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useRef, useState, type ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { api, type Comment } from '../api'
import { cx, inputCls, relTime } from '../lib'
import { Button, ErrorNote, Icon } from '../ui'

export interface CommentTarget {
  projectId: number
  type: 'run' | 'finding' | 'event' | 'proposal' | 'page'
  id: string
  runId?: number
}

const KINDS: { kind: Comment['kind']; label: string; hint: string }[] = [
  { kind: 'question', label: 'Question', hint: 'The agent answers in a conversation.' },
  { kind: 'correction', label: 'Correction', hint: 'The agent answers and proposes a change to its knowledge, rules or playbooks — you review it.' },
  { kind: 'note', label: 'Note', hint: 'Kept with the run; the agent sees it next time.' },
]

/** Comment on anything: a question, a correction the agent learns from, or a plain note. */
export function CommentForm({ target, quote, onDone, autoFocus }: { target: CommentTarget; quote?: string; onDone?: (c: Comment) => void; autoFocus?: boolean }) {
  const qc = useQueryClient()
  const [kind, setKind] = useState<Comment['kind']>('correction')
  const [body, setBody] = useState('')
  const m = useMutation({
    mutationFn: () => api.addComment(target.projectId, { target_type: target.type, target_id: target.id, body, kind, quote, run_id: target.runId }),
    onSuccess: (c) => {
      setBody('')
      void qc.invalidateQueries()
      onDone?.(c)
    },
  })
  return (
    <form
      className="space-y-2"
      onSubmit={(e) => {
        e.preventDefault()
        if (body.trim()) m.mutate()
      }}
    >
      {quote ? <blockquote className="border-l-2 border-sky-300 pl-2 text-xs text-stone-600 italic line-clamp-3">{quote}</blockquote> : null}
      <div className="flex gap-1">
        {KINDS.map((k) => (
          <button
            type="button"
            key={k.kind}
            onClick={() => setKind(k.kind)}
            className={cx('rounded-full px-2.5 py-1 text-xs font-medium', kind === k.kind ? 'bg-stone-900 text-white' : 'bg-stone-100 text-stone-600 hover:bg-stone-200')}
          >
            {k.label}
          </button>
        ))}
      </div>
      <textarea
        className={inputCls}
        rows={2}
        autoFocus={autoFocus}
        value={body}
        onChange={(e) => setBody(e.target.value)}
        placeholder={kind === 'question' ? 'Why is this here? What does it mean for…' : kind === 'correction' ? 'This is expected because… / Next time, check…' : 'A note for later'}
      />
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs text-stone-500">{KINDS.find((k) => k.kind === kind)?.hint}</span>
        <Button size="sm" variant="primary" type="submit" loading={m.isPending} disabled={!body.trim()}>
          Send
        </Button>
      </div>
      <ErrorNote error={m.error} />
    </form>
  )
}

export function CommentList({ comments, projectId }: { comments: Comment[]; projectId: number }) {
  if (!comments.length) return null
  return (
    <ul className="space-y-2">
      {comments.map((c) => (
        <li key={c.id} className="rounded-lg border border-stone-200 bg-white p-3 text-sm">
          <div className="mb-1 flex flex-wrap items-center gap-2 text-xs text-stone-500">
            <span className={cx('rounded px-1.5 py-0.5 font-medium', c.kind === 'correction' ? 'bg-sky-50 text-sky-800' : c.kind === 'question' ? 'bg-violet-50 text-violet-800' : 'bg-stone-100 text-stone-600')}>
              {c.kind}
            </span>
            <span>on {c.target_type === 'finding' ? `finding ${c.target_id}` : c.target_type}</span>
            <span>· {relTime(c.created_at)}</span>
            {c.conversation_id ? (
              <Link to={`/p/${projectId}/ask/${c.conversation_id}`} className="ml-auto font-medium text-sky-700 hover:underline">
                Agent's answer →
              </Link>
            ) : null}
          </div>
          {c.quote ? <blockquote className="mb-1 border-l-2 border-stone-200 pl-2 text-xs text-stone-500 italic line-clamp-2">{c.quote}</blockquote> : null}
          <div className="whitespace-pre-wrap text-stone-800">{c.body}</div>
        </li>
      ))}
    </ul>
  )
}

/**
 * Wraps content so people can select any text in it and comment on exactly that passage.
 * The selection becomes the comment's quote.
 */
export function Commentable({ target, children, className }: { target: CommentTarget; children: ReactNode; className?: string }) {
  const ref = useRef<HTMLDivElement>(null)
  const [sel, setSel] = useState<{ text: string; top: number; left: number } | null>(null)
  const [open, setOpen] = useState(false)
  const [done, setDone] = useState<Comment | null>(null)

  function onMouseUp() {
    if (open) return
    const s = window.getSelection()
    const text = s?.toString().trim() ?? ''
    if (!s || !text || !ref.current || s.rangeCount === 0 || !ref.current.contains(s.anchorNode)) {
      setSel(null)
      return
    }
    const r = s.getRangeAt(0).getBoundingClientRect()
    const box = ref.current.getBoundingClientRect()
    setSel({ text: text.slice(0, 600), top: r.bottom - box.top + 6, left: Math.max(0, Math.min(r.left - box.left, box.width - 340)) })
    setDone(null)
  }

  return (
    <div ref={ref} className={cx('doc-selectable relative', className)} onMouseUp={onMouseUp}>
      {children}
      {sel && !open ? (
        <button
          className="absolute z-20 inline-flex items-center gap-1.5 rounded-lg bg-stone-900 px-2.5 py-1.5 text-xs font-medium text-white shadow-lg hover:bg-stone-700"
          style={{ top: sel.top, left: sel.left }}
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => setOpen(true)}
        >
          <Icon name="comment" className="size-3.5" /> Comment on selection
        </button>
      ) : null}
      {sel && open ? (
        <div className="absolute z-20 w-[340px] rounded-xl border border-stone-200 bg-white p-3 shadow-xl" style={{ top: sel.top, left: sel.left }}>
          <div className="mb-2 flex items-center justify-between">
            <span className="text-sm font-semibold">Comment</span>
            <button
              className="text-stone-400 hover:text-stone-700"
              aria-label="Close"
              onClick={() => {
                setOpen(false)
                setSel(null)
              }}
            >
              <Icon name="close" className="size-4" />
            </button>
          </div>
          <CommentForm
            target={target}
            quote={sel.text}
            autoFocus
            onDone={(c) => {
              setDone(c)
              setOpen(false)
              setSel(null)
            }}
          />
        </div>
      ) : null}
      {done ? (
        <div className="fixed right-6 bottom-6 z-30 flex items-center gap-3 rounded-xl bg-stone-900 px-4 py-3 text-sm text-white shadow-xl">
          Comment saved.
          {done.conversation_id ? (
            <Link to={`/p/${target.projectId}/ask/${done.conversation_id}`} className="font-medium text-sky-300 hover:underline">
              See the agent's answer →
            </Link>
          ) : null}
          <button onClick={() => setDone(null)} aria-label="Dismiss" className="text-stone-400 hover:text-white">
            <Icon name="close" className="size-4" />
          </button>
        </div>
      ) : null}
    </div>
  )
}
