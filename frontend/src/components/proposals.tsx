import { useMutation, useQueryClient } from '@tanstack/react-query'
import { diffLines } from 'diff'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type EvalRun, type Proposal } from '../api'
import { Button, ErrorNote, Icon } from '../ui'
import { cx, inputCls, relTime } from '../lib'

const SOURCE_LABEL: Record<Proposal['source'], string> = {
  run: 'Proposed during a run',
  reflect: 'From a reflection',
  chat: 'From a conversation',
  comment: 'From your comment',
  user: 'Proposed by a person',
}

const KIND_LABEL: Record<string, string> = {
  fact: 'Fact',
  playbook: 'Playbook',
  rule: 'Rule',
  agent: 'Agent',
  dashboard: 'Dashboard',
  query: 'Query',
  eval: 'Test case',
}

/** What the test cases say about a change: current vs proposed, regressions first. */
export function EvalSummary({ run, projectId }: { run: EvalRun; projectId: number }) {
  const s = run.summary
  if (run.status === 'queued' || run.status === 'running')
    return <div className="text-xs text-stone-500">Running {run.cases.length} test case{run.cases.length === 1 ? '' : 's'} against the current and the proposed version…</div>
  if (run.status === 'failed') return <div className="text-xs text-critical-ink">Evaluation failed: {run.error}</div>
  const regressions = s.regressions ?? []
  const improvements = s.improvements ?? []
  return (
    <div className={cx('rounded-lg px-3 py-2 text-xs', regressions.length ? 'bg-red-50 text-critical-ink' : 'bg-green-50 text-good-ink')}>
      <span className="font-semibold">
        {regressions.length ? `${regressions.length} regression${regressions.length === 1 ? '' : 's'}` : 'No regressions'}
      </span>
      {' · '}
      {s.total ?? run.cases.length} cases · passing now {s.current ?? 0}
      {s.proposed !== undefined ? ` → with change ${s.proposed}` : ''}
      {improvements.length ? ` · fixes ${improvements.join(', ')}` : ''}
      {regressions.length ? ` · breaks ${regressions.join(', ')}` : ''}
      <Link to={`/p/${projectId}/evals?run=${run.id}`} className="ml-2 underline">
        details
      </Link>
    </div>
  )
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

export function ProposalCard({ proposal, compact, projectId }: { proposal: Proposal; compact?: boolean; projectId?: number }) {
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
  const evaluate = useMutation({
    mutationFn: () => api.evaluateProposal(proposal.id),
    onSuccess: () => void qc.invalidateQueries(),
  })
  const pending = proposal.status === 'pending'
  const removing = proposal.mode === 'delete'
  return (
    <div className="rounded-xl border border-stone-200 bg-white p-4 shadow-xs">
      <div className="mb-2 flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <Icon name="file" className="size-4 text-stone-400" />
            <span className="rounded bg-stone-100 px-1.5 py-0.5 text-[11px] font-medium text-stone-600">{KIND_LABEL[proposal.kind] ?? proposal.kind}</span>
            <span className="font-mono text-sm font-medium text-stone-900">{proposal.path}</span>
            {proposal.current === null && pending && !removing ? (
              <span className="rounded bg-sky-100 px-1.5 py-0.5 text-[11px] font-semibold text-sky-800">NEW</span>
            ) : null}
            {removing ? <span className="rounded bg-red-50 px-1.5 py-0.5 text-[11px] font-semibold text-critical-ink">REMOVE</span> : null}
          </div>
          <div className="mt-0.5 text-xs text-stone-500">
            {SOURCE_LABEL[proposal.source] ?? proposal.source}
            {proposal.agent ? ` by ${proposal.agent}` : ''} · {relTime(proposal.created_at)}
            {proposal.reason ? ` · ${proposal.reason}` : ''}
          </div>
        </div>
        {!pending ? (
          <span className={cx('rounded-md px-2 py-0.5 text-xs font-medium', proposal.status === 'accepted' ? 'bg-green-50 text-good-ink' : 'bg-stone-100 text-stone-500')}>
            {proposal.status}
            {proposal.resolution ? ` · ${proposal.resolution}` : ''}
          </span>
        ) : null}
      </div>
      {proposal.eval && projectId ? (
        <div className="mb-2">
          <EvalSummary run={proposal.eval} projectId={projectId} />
        </div>
      ) : null}
      {editing ? (
        <textarea className={cx(inputCls, 'font-mono text-xs')} rows={Math.min(16, text.split('\n').length + 2)} value={text} onChange={(e) => setText(e.target.value)} />
      ) : pending && proposal.after !== null && !compact ? (
        <Diff before={proposal.current} after={proposal.after} />
      ) : removing ? (
        <p className="text-xs text-stone-500">Removes the file. It stays in the history and can be restored.</p>
      ) : (
        <pre className="max-h-60 overflow-auto rounded-lg bg-stone-50 p-3 text-xs whitespace-pre-wrap text-stone-700">{proposal.content}</pre>
      )}
      <ErrorNote error={accept.error ?? reject.error ?? evaluate.error} />
      {pending ? (
        <div className="mt-3 flex flex-wrap justify-end gap-2">
          <Button size="sm" variant="ghost" onClick={() => reject.mutate()} loading={reject.isPending}>
            Reject
          </Button>
          {!compact ? (
            <Button size="sm" variant="secondary" icon="beaker" onClick={() => evaluate.mutate()} loading={evaluate.isPending} title="Replay the agents' test cases with and without this change">
              Run tests
            </Button>
          ) : null}
          {!removing ? (
            <Button size="sm" variant="secondary" icon="edit" onClick={() => setEditing((v) => !v)}>
              {editing ? 'Cancel edit' : 'Edit'}
            </Button>
          ) : null}
          <Button size="sm" variant="primary" icon="check" onClick={() => accept.mutate()} loading={accept.isPending}>
            {editing ? 'Save & accept' : removing ? 'Remove file' : 'Accept'}
          </Button>
        </div>
      ) : null}
    </div>
  )
}
