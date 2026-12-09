import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type ActionRequest } from '../api'
import { Button, Card, ErrorNote, Icon } from '../ui'
import { cx, inputCls, relTime } from '../lib'

const STATUS_STYLE: Record<ActionRequest['status'], string> = {
  pending: 'bg-amber-100 text-amber-900',
  approved: 'bg-green-50 text-good-ink',
  rejected: 'bg-stone-100 text-stone-600',
  failed: 'bg-red-50 text-critical-ink',
}

/** A tool call an agent wants to make on a source set to "ask". Deciding resumes the paused run. */
export function ActionCard({ action, projectId }: { action: ActionRequest; projectId?: number }) {
  const qc = useQueryClient()
  const [note, setNote] = useState('')
  const decide = useMutation({
    mutationFn: (approve: boolean) => (approve ? api.approveAction(action.id, note) : api.rejectAction(action.id, note)),
    onSuccess: () => void qc.invalidateQueries(),
  })
  const pauses = action.tool_call_id !== null
  const pending = action.status === 'pending'
  return (
    <Card className={cx('p-4', pending && 'border-amber-300 bg-amber-50/40')}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <Icon name="shield" className="size-4 text-stone-500" />
            <span className="font-mono text-sm font-medium">
              {action.source}.{action.tool}
            </span>
            <span className="text-xs text-stone-500">
              {action.agent ? `requested by ${action.agent}` : ''} · {relTime(action.created_at)}
              {action.run_id && projectId ? (
                <>
                  {' · '}
                  <Link className="hover:underline" to={`/p/${projectId}/runs/${action.run_id}`}>
                    run #{action.run_id}
                  </Link>
                </>
              ) : null}
            </span>
          </div>
          {action.reason ? <p className="mt-1 text-sm text-stone-700">{action.reason}</p> : null}
          <pre className="mt-2 overflow-auto rounded bg-stone-50 p-2 text-xs">{JSON.stringify(action.args, null, 2)}</pre>
          {action.note ? (
            <p className="mt-2 text-xs text-stone-600">
              <span className="font-medium">Your note:</span> {action.note}
            </p>
          ) : null}
          {action.result ? (
            <pre className={cx('mt-2 max-h-40 overflow-auto rounded p-2 text-xs', action.result.error ? 'bg-red-50 text-critical-ink' : 'bg-green-50 text-good-ink')}>
              {action.result.error ?? JSON.stringify(action.result.value, null, 2)}
            </pre>
          ) : null}
        </div>
        {!pending ? <span className={cx('rounded px-2 py-0.5 text-xs font-medium', STATUS_STYLE[action.status])}>{action.status}</span> : null}
      </div>
      {pending ? (
        <div className="mt-3 space-y-2">
          <input
            className={inputCls}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder={pauses ? 'Optional note for the agent, e.g. “Jonas already called them”' : 'Optional note'}
          />
          <div className="flex flex-wrap items-center justify-end gap-2">
            <span className="mr-auto text-xs text-stone-500">
              {pauses ? 'The run is paused on this call and continues as soon as you decide.' : 'Approving runs the call now.'}
            </span>
            <Button size="sm" variant="ghost" loading={decide.isPending && decide.variables === false} onClick={() => decide.mutate(false)}>
              Reject
            </Button>
            <Button size="sm" variant="primary" icon="check" loading={decide.isPending && decide.variables === true} onClick={() => decide.mutate(true)}>
              {pauses ? 'Approve' : 'Approve & run'}
            </Button>
          </div>
        </div>
      ) : null}
      <ErrorNote error={decide.error} />
    </Card>
  )
}
