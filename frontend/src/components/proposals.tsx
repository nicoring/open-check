import { useMutation, useQueryClient } from '@tanstack/react-query'
import { diffLines } from 'diff'
import { useState } from 'react'
import { api, type Proposal } from '../api'
import { Button, ErrorNote, Icon } from '../ui'
import { cx, inputCls, relTime } from '../lib'

const SOURCE_LABEL: Record<Proposal['source'], string> = {
  run: 'Learned during a check',
  training: 'Learned during training',
  feedback: 'From your feedback',
  chat: 'From a conversation',
}

export function Diff({ before, after }: { before: string | null; after: string }) {
  const parts = diffLines(before ?? '', after)
  return (
    <pre className="max-h-96 overflow-auto rounded-lg border border-stone-200 bg-white text-xs leading-relaxed">
      {parts.map((p, i) => {
        const lines = p.value.replace(/\n$/, '').split('\n')
        if (!p.added && !p.removed && lines.length > 6) {
          // collapse long unchanged stretches
          const head = lines.slice(0, 2)
          const tail = lines.slice(-2)
          return (
            <div key={i} className="px-3 text-stone-500">
              {head.map((l, j) => (
                <div key={j}>{'  ' + l}</div>
              ))}
              <div className="text-stone-400 italic">{`  … ${lines.length - 4} unchanged lines …`}</div>
              {tail.map((l, j) => (
                <div key={`t${j}`}>{'  ' + l}</div>
              ))}
            </div>
          )
        }
        return (
          <div
            key={i}
            className={cx('px-3', p.added && 'bg-green-50 text-good-ink', p.removed && 'bg-red-50 text-critical-ink line-through', !p.added && !p.removed && 'text-stone-500')}
          >
            {lines.map((l, j) => (
              <div key={j}>{(p.added ? '+ ' : p.removed ? '- ' : '  ') + l}</div>
            ))}
          </div>
        )
      })}
    </pre>
  )
}

export function ProposalCard({ proposal, compact }: { proposal: Proposal; compact?: boolean }) {
  const qc = useQueryClient()
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState(proposal.content)
  const accept = useMutation({
    mutationFn: () => api.acceptProposal(proposal.id, editing ? text : undefined),
    onSuccess: () => void qc.invalidateQueries(),
  })
  const reject = useMutation({
    mutationFn: () => api.rejectProposal(proposal.id),
    onSuccess: () => void qc.invalidateQueries(),
  })
  const pending = proposal.status === 'pending'
  return (
    <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-xs">
      <div className="mb-2 flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <Icon name="book" className="size-4 text-stone-400" />
            <span className="font-mono text-sm font-medium text-stone-900">{proposal.page}</span>
            {proposal.current === null && pending ? (
              <span className="rounded bg-sky-100 px-1.5 py-0.5 text-[11px] font-semibold text-sky-800">NEW PAGE</span>
            ) : null}
          </div>
          <div className="mt-0.5 text-xs text-stone-500">
            {SOURCE_LABEL[proposal.source]} · {relTime(proposal.created_at)}
            {proposal.reason ? ` · ${proposal.reason}` : ''}
          </div>
        </div>
        {!pending ? (
          <span className={cx('rounded-md px-2 py-0.5 text-xs font-medium', proposal.status === 'accepted' ? 'bg-green-50 text-good-ink' : 'bg-stone-100 text-stone-500')}>
            {proposal.status}
          </span>
        ) : null}
      </div>
      {editing ? (
        <textarea className={cx(inputCls, 'font-mono text-xs')} rows={Math.min(16, text.split('\n').length + 2)} value={text} onChange={(e) => setText(e.target.value)} />
      ) : pending && proposal.after !== null && !compact ? (
        <Diff before={proposal.current} after={proposal.after} />
      ) : (
        <pre className="max-h-60 overflow-auto rounded-lg bg-stone-50 p-3 text-xs whitespace-pre-wrap text-stone-700">{proposal.content}</pre>
      )}
      <ErrorNote error={accept.error ?? reject.error} />
      {pending ? (
        <div className="mt-3 flex flex-wrap justify-end gap-2">
          <Button size="sm" variant="ghost" onClick={() => reject.mutate()} loading={reject.isPending}>
            Reject
          </Button>
          <Button size="sm" variant="secondary" icon="edit" onClick={() => setEditing((v) => !v)}>
            {editing ? 'Cancel edit' : 'Edit'}
          </Button>
          <Button size="sm" variant="primary" icon="check" onClick={() => accept.mutate()} loading={accept.isPending}>
            {editing ? 'Save & accept' : 'Accept'}
          </Button>
        </div>
      ) : null}
    </div>
  )
}
