import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, type Finding } from '../api'
import { cx, inputCls } from '../lib'
import { Button, Icon, LabelChip, StateChip } from '../ui'
import { CommentForm } from './comments'

export function FindingCard({
  finding,
  projectId,
  onAsk,
  agentName,
  defaultOpen = false,
}: {
  finding: Finding
  projectId: number
  onAsk?: (f: Finding) => void
  agentName?: string
  defaultOpen?: boolean
}) {
  const [open, setOpen] = useState(defaultOpen)
  const d = finding.data
  const resolved = finding.state === 'resolved'
  const top = finding.labels.map((l) => l.toLowerCase())
  return (
    <article
      className={cx(
        'rounded-xl border border-stone-200 bg-white shadow-xs transition-shadow',
        resolved ? 'opacity-75' : 'hover:shadow-sm',
        top.includes('critical') && !resolved && 'border-l-4 border-l-critical',
        top.includes('high') && !resolved && 'border-l-4 border-l-red-300',
      )}
    >
      <button className="flex w-full items-start gap-3 p-4 text-left" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
        <div className="min-w-0 flex-1">
          <div className="mb-1.5 flex flex-wrap items-center gap-1.5">
            {finding.labels.map((l) => (
              <LabelChip key={l} label={l} />
            ))}
            <StateChip state={finding.state} since={finding.first_seen_at} />
            {finding.entity ? <span className="text-xs text-stone-400">· {finding.entity}</span> : null}
            {agentName ? <span className="text-xs text-stone-400">· {agentName}</span> : null}
          </div>
          <h3 className="font-semibold text-stone-900">{finding.title}</h3>
          {d.summary ? <p className="mt-1 text-sm text-stone-600">{d.summary}</p> : null}
          {d.action && !open ? (
            <p className="mt-2 flex items-start gap-1.5 text-sm text-stone-800">
              <Icon name="arrowRight" className="mt-0.5 size-3.5 shrink-0 text-stone-400" />
              <span>{d.action}</span>
            </p>
          ) : null}
        </div>
        <Icon name="chevron" className={cx('mt-1 size-4 shrink-0 text-stone-400 transition-transform', open && 'rotate-90')} />
      </button>
      {open ? (
        <div className="border-t border-stone-100 px-4 pt-3 pb-4">
          {d.evidence?.length ? (
            <div className="mb-3">
              <div className="mb-1.5 text-xs font-semibold tracking-wider text-stone-500 uppercase">Evidence</div>
              <ul className="space-y-1.5">
                {d.evidence.map((e, i) => (
                  <li key={i} className="flex items-start gap-2 text-sm">
                    <span className="mt-px shrink-0 rounded bg-stone-100 px-1.5 py-0.5 font-mono text-[11px] text-stone-600">{e.source}</span>
                    <span className="text-stone-700">{e.detail}</span>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
          {d.action ? (
            <div className="mb-3 rounded-lg bg-sky-50 p-3 text-sm text-sky-950">
              <span className="font-semibold">Recommended: </span>
              {d.action}
            </div>
          ) : null}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="text-xs text-stone-500">
              {typeof d.confidence === 'number' ? `Confidence ${Math.round(d.confidence * 100)}% · ` : ''}key <code className="font-mono">{finding.key}</code>
            </div>
            {onAsk ? (
              <Button size="sm" variant="primary" icon="chat" onClick={() => onAsk(finding)}>
                Ask about this
              </Button>
            ) : null}
          </div>
          {!resolved ? <Feedback finding={finding} projectId={projectId} /> : null}
        </div>
      ) : null}
    </article>
  )
}

function Feedback({ finding, projectId }: { finding: Finding; projectId: number }) {
  const qc = useQueryClient()
  const [mode, setMode] = useState<'idle' | 'why' | 'comment'>('idle')
  const [note, setNote] = useState(finding.feedback_note ?? '')
  const m = useMutation({
    mutationFn: (body: { verdict: Finding['feedback']; note?: string }) => api.feedback(finding.id, body),
    onSuccess: () => {
      setMode('idle')
      void qc.invalidateQueries()
    },
  })
  const verdict = finding.feedback
  return (
    <div className="mt-3 rounded-lg border border-stone-100 bg-stone-50 p-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="text-stone-600">Useful?</span>
        <Button size="sm" variant={verdict === 'useful' ? 'primary' : 'secondary'} icon="thumbUp" onClick={() => m.mutate({ verdict: 'useful' })}>
          Yes
        </Button>
        <Button size="sm" variant={verdict === 'not_useful' ? 'primary' : 'secondary'} icon="thumbDown" onClick={() => setMode('why')}>
          No
        </Button>
        <Button size="sm" variant="ghost" icon="comment" onClick={() => setMode(mode === 'comment' ? 'idle' : 'comment')}>
          Comment
        </Button>
        {verdict ? <span className="text-xs text-stone-500">Recorded as {verdict.replace('_', ' ')}.</span> : null}
      </div>
      {mode === 'why' ? (
        <form
          className="mt-2 space-y-2"
          onSubmit={(e) => {
            e.preventDefault()
            m.mutate({ verdict: 'not_useful', note })
          }}
        >
          <textarea
            className={inputCls}
            rows={2}
            autoFocus
            placeholder="Why not? e.g. “Expected — they are migrating their tracking SDK this week.”"
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs text-stone-500">With a reason, the agent proposes a rule or fact so it does better next time. You review it.</span>
            <div className="flex gap-2">
              <Button size="sm" variant="ghost" type="button" onClick={() => setMode('idle')}>
                Cancel
              </Button>
              <Button size="sm" variant="primary" type="submit" loading={m.isPending}>
                Save
              </Button>
            </div>
          </div>
        </form>
      ) : null}
      {mode === 'comment' ? (
        <div className="mt-2">
          <CommentForm
            target={{ projectId, type: 'finding', id: finding.key, runId: finding.run_id }}
            quote={`Finding \`${finding.key}\`: ${finding.title}`}
            onDone={() => setMode('idle')}
          />
        </div>
      ) : null}
    </div>
  )
}
