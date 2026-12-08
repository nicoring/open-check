import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, type Insight } from '../api'
import { Button, Icon, SeverityBadge, StateChip } from '../ui'
import { cx, inputCls } from '../lib'

const KIND_LABEL: Record<string, string> = {
  risk: 'Risk',
  opportunity: 'Opportunity',
  incident: 'Incident',
  trend: 'Trend',
  data_quality: 'Data quality',
}

export function InsightCard({
  insight,
  onAsk,
  flowName,
  defaultOpen = false,
}: {
  insight: Insight
  onAsk?: (i: Insight) => void
  flowName?: string
  defaultOpen?: boolean
}) {
  const [open, setOpen] = useState(defaultOpen)
  const d = insight.data
  const resolved = insight.state === 'resolved'
  return (
    <article
      className={cx(
        'rounded-xl border bg-white shadow-xs transition-shadow',
        resolved ? 'border-stone-200 opacity-75' : 'border-stone-200 hover:shadow-sm',
        insight.severity === 'critical' && !resolved && 'border-l-4 border-l-critical',
        insight.severity === 'high' && !resolved && 'border-l-4 border-l-red-300',
      )}
    >
      <button className="flex w-full items-start gap-3 p-4 text-left" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
        <div className="min-w-0 flex-1">
          <div className="mb-1.5 flex flex-wrap items-center gap-1.5">
            <SeverityBadge severity={insight.severity} />
            <StateChip state={insight.state} since={insight.first_seen_at} />
            <span className="text-xs text-stone-500">{KIND_LABEL[d.kind] ?? d.kind}</span>
            {insight.entity ? <span className="text-xs text-stone-400">· {insight.entity}</span> : null}
            {flowName ? <span className="text-xs text-stone-400">· {flowName}</span> : null}
          </div>
          <h3 className="font-semibold text-stone-900">{insight.title}</h3>
          <p className="mt-1 text-sm text-stone-600">{d.summary}</p>
          {d.recommended_action && !open ? (
            <p className="mt-2 flex items-start gap-1.5 text-sm text-stone-800">
              <Icon name="arrowRight" className="mt-0.5 size-3.5 shrink-0 text-stone-400" />
              <span>{d.recommended_action}</span>
            </p>
          ) : null}
        </div>
        <Icon name="chevron" className={cx('mt-1 size-4 shrink-0 text-stone-400 transition-transform', open && 'rotate-90')} />
      </button>
      {open ? (
        <div className="border-t border-stone-100 px-4 pt-3 pb-4">
          {d.evidence.length ? (
            <div className="mb-3">
              <div className="mb-1.5 text-xs font-semibold uppercase tracking-wider text-stone-500">Evidence</div>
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
          {d.recommended_action ? (
            <div className="mb-3 rounded-lg bg-sky-50 p-3 text-sm text-sky-950">
              <span className="font-semibold">Recommended: </span>
              {d.recommended_action}
            </div>
          ) : null}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="text-xs text-stone-500">
              Confidence {Math.round(d.confidence * 100)}% · key <code className="font-mono">{insight.key}</code>
            </div>
            <div className="flex items-center gap-1">
              {onAsk ? (
                <Button size="sm" variant="primary" icon="chat" onClick={() => onAsk(insight)}>
                  Ask about this
                </Button>
              ) : null}
            </div>
          </div>
          {!resolved ? <Feedback insight={insight} /> : null}
        </div>
      ) : null}
    </article>
  )
}

function Feedback({ insight }: { insight: Insight }) {
  const qc = useQueryClient()
  const [mode, setMode] = useState<'idle' | 'note'>('idle')
  const [note, setNote] = useState(insight.feedback_note ?? '')
  const [pendingVerdict, setPendingVerdict] = useState<Insight['feedback']>(insight.feedback)
  const m = useMutation({
    mutationFn: (body: { feedback: Insight['feedback']; note?: string }) => api.feedback(insight.id, body),
    onSuccess: () => {
      setMode('idle')
      void qc.invalidateQueries()
    },
  })
  const verdict = insight.feedback
  return (
    <div className="mt-3 rounded-lg border border-stone-100 bg-stone-50 p-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="text-stone-600">Was this useful?</span>
        <Button
          size="sm"
          variant={verdict === 'useful' ? 'primary' : 'secondary'}
          icon="thumbUp"
          onClick={() => {
            setPendingVerdict('useful')
            m.mutate({ feedback: 'useful' })
          }}
        >
          Yes
        </Button>
        <Button
          size="sm"
          variant={verdict === 'not_useful' ? 'primary' : 'secondary'}
          icon="thumbDown"
          onClick={() => {
            setPendingVerdict('not_useful')
            setMode('note')
          }}
        >
          No
        </Button>
        <Button
          size="sm"
          variant="ghost"
          icon="edit"
          onClick={() => {
            setPendingVerdict(verdict)
            setMode('note')
          }}
        >
          Add context
        </Button>
        {verdict ? <span className="text-xs text-stone-500">Thanks — recorded as {verdict.replace('_', ' ')}.</span> : null}
      </div>
      {mode === 'note' ? (
        <form
          className="mt-2 space-y-2"
          onSubmit={(e) => {
            e.preventDefault()
            m.mutate({ feedback: pendingVerdict, note })
          }}
        >
          <textarea
            className={inputCls}
            rows={2}
            autoFocus
            placeholder="Why? e.g. “Expected — they are migrating their tracking SDK this week.”"
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs text-stone-500">Your note is proposed to the knowledge base, so future runs learn from it.</span>
            <div className="flex gap-2">
              <Button size="sm" variant="ghost" type="button" onClick={() => setMode('idle')}>
                Cancel
              </Button>
              <Button size="sm" variant="primary" type="submit" loading={m.isPending}>
                Save feedback
              </Button>
            </div>
          </div>
        </form>
      ) : null}
    </div>
  )
}
