import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api, type ActionRequest, type Expectation, type Finding, type RunDetail } from '../api'
import { CommentList, Commentable } from '../components/comments'
import { DocumentView } from '../components/document'
import { FindingCard } from '../components/findings'
import { ProposalCard } from '../components/proposals'
import { AskDrawer, RunButton, RunList } from '../components/runs'
import { Trace } from '../components/trace'
import { Button, Card, ErrorNote, Field, Icon, Loading, Modal, PageHeader, RunStatusBadge, SectionTitle, Spinner } from '../ui'
import { compact, cx, duration, findingRank, inputCls, relTime } from '../lib'
import { useProjectId } from '../hooks'

export function RunPage() {
  const pid = useProjectId()
  const { rid } = useParams()
  const runId = Number(rid)
  const run = useQuery({
    queryKey: ['run', runId],
    queryFn: () => api.run(runId),
    refetchInterval: (q) => (q.state.data && ['succeeded', 'failed'].includes(q.state.data.status) ? false : 1000),
  })
  const [asking, setAsking] = useState<{ open: boolean; finding: Finding | null }>({ open: false, finding: null })
  const [savingCase, setSavingCase] = useState(false)
  if (run.isLoading) return <Loading />
  if (run.error) return <ErrorNote error={run.error} />
  const r = run.data!
  const active = r.status === 'queued' || r.status === 'running'
  const open = r.findings.filter((f) => f.state !== 'resolved').sort((a, b) => findingRank(a) - findingRank(b))
  const resolved = r.findings.filter((f) => f.state === 'resolved')
  return (
    <div>
      <PageHeader
        title={
          <span className="flex items-center gap-3">
            <Link to={`/p/${pid}/agents/${r.agent}`} className="hover:underline">
              {r.agent_name}
            </Link>
            <span className="text-stone-400">#{r.id}</span>
            <RunStatusBadge status={r.status} />
          </span>
        }
        subtitle={
          <span className="flex flex-wrap gap-x-3 gap-y-1">
            <span>
              {r.trigger === 'agent' ? 'handed over' : r.trigger} · {relTime(r.created_at)} · {duration(r.started_at, r.finished_at)}
            </span>
            <span className="font-mono text-xs">{r.model}</span>
            {r.usage.source_calls !== undefined ? <span>{r.usage.source_calls} source calls</span> : null}
            {r.usage.requests !== undefined ? <span>{r.usage.requests} model requests</span> : null}
            {r.usage.input_tokens !== undefined ? (
              <span>
                {compact(r.usage.input_tokens)} in / {compact(r.usage.output_tokens)} out tokens
              </span>
            ) : null}
            {r.parent_run_id ? (
              <Link className="text-sky-700 hover:underline" to={`/p/${pid}/runs/${r.parent_run_id}`}>
                started by run #{r.parent_run_id}
              </Link>
            ) : null}
            {r.eval_run_id ? (
              <Link className="text-sky-700 hover:underline" to={`/p/${pid}/evals?run=${r.eval_run_id}`}>
                test run #{r.eval_run_id}
              </Link>
            ) : null}
          </span>
        }
        actions={
          r.trigger === 'eval' ? null : (
            <>
              <Button icon="chat" onClick={() => setAsking({ open: true, finding: null })} disabled={active}>
                Ask
              </Button>
              <Button icon="beaker" onClick={() => setSavingCase(true)} disabled={active || r.status === 'failed' || !r.snapshot_id} title={r.snapshot_id ? 'Keep this run’s data and your expectations as a regression test' : 'This run recorded no source data'}>
                Save as test
              </Button>
              <RunButton projectId={pid} agent={r.agent} variant="secondary" label="Run again" />
            </>
          )
        }
      />
      {r.input ? (
        <Card className="mb-6 p-4 text-sm">
          <span className="font-medium text-stone-500">Input: </span>
          <span className="whitespace-pre-wrap">{r.input}</span>
        </Card>
      ) : null}
      {r.error ? (
        <div className="mb-6">
          <ErrorNote error={r.error} />
        </div>
      ) : null}
      {r.actions.length ? (
        <div className="mb-6 space-y-2">
          <SectionTitle>Actions requested</SectionTitle>
          {r.actions.map((a) => (
            <ActionCard key={a.id} action={a} />
          ))}
        </div>
      ) : null}
      <div className="grid gap-8 lg:grid-cols-5">
        <div className="space-y-6 lg:col-span-3">
          {active ? (
            <Card className="flex items-center gap-2 p-5 text-sm text-stone-600">
              <Spinner /> The agent is working. Its steps appear on the right as they happen.
            </Card>
          ) : r.document ? (
            <Card className="p-6">
              <Commentable target={{ projectId: pid, type: 'run', id: String(r.id), runId: r.id }}>
                <DocumentView document={r.document} panels={r.panels} />
              </Commentable>
              <p className="mt-4 border-t border-stone-100 pt-3 text-xs text-stone-400">
                Select any text to ask about it or correct it. Corrections become proposed rules, facts or playbook changes you review.
              </p>
            </Card>
          ) : null}
          {r.data ? (
            <section>
              <SectionTitle>Structured data</SectionTitle>
              <pre className="max-h-96 overflow-auto rounded-xl border border-stone-200 bg-white p-4 text-xs">{JSON.stringify(r.data, null, 2)}</pre>
            </section>
          ) : null}
          {r.findings.length ? (
            <section className="space-y-3">
              <SectionTitle>Findings ({open.length} open)</SectionTitle>
              {open.map((f) => (
                <FindingCard key={f.id} finding={f} projectId={pid} onAsk={r.trigger === 'eval' ? undefined : (x) => setAsking({ open: true, finding: x })} />
              ))}
              {resolved.length ? <div className="pt-2 text-xs font-semibold tracking-wider text-stone-500 uppercase">Resolved</div> : null}
              {resolved.map((f) => (
                <FindingCard key={f.id} finding={f} projectId={pid} />
              ))}
            </section>
          ) : null}
          {r.comments.length ? (
            <section>
              <SectionTitle>Comments</SectionTitle>
              <CommentList comments={r.comments} projectId={pid} />
            </section>
          ) : null}
          {r.proposals.length ? (
            <section className="space-y-2">
              <SectionTitle>Changes proposed during this run</SectionTitle>
              {r.proposals.map((p) => (
                <ProposalCard key={p.id} proposal={p} projectId={pid} />
              ))}
            </section>
          ) : null}
          {r.children.length ? (
            <section>
              <SectionTitle>Handed over to</SectionTitle>
              <RunList runs={r.children} showAgent />
            </section>
          ) : null}
        </div>
        <aside className="lg:col-span-2">
          <SectionTitle>Steps ({r.events.length})</SectionTitle>
          <Card className="p-4">
            <Trace steps={r.events} live={active} />
          </Card>
        </aside>
      </div>
      <AskDrawer projectId={pid} agent={r.agent} runId={r.id} finding={asking.finding} open={asking.open} onClose={() => setAsking({ open: false, finding: null })} />
      {savingCase ? <SaveCaseModal run={r} onClose={() => setSavingCase(false)} /> : null}
    </div>
  )
}

export function ActionCard({ action }: { action: ActionRequest }) {
  const qc = useQueryClient()
  const approve = useMutation({ mutationFn: () => api.approveAction(action.id), onSuccess: () => void qc.invalidateQueries() })
  const reject = useMutation({ mutationFn: () => api.rejectAction(action.id), onSuccess: () => void qc.invalidateQueries() })
  return (
    <Card className={cx('p-4', action.status === 'pending' && 'border-amber-300 bg-amber-50/40')}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <Icon name="shield" className="size-4 text-stone-500" />
            <span className="font-mono text-sm font-medium">
              {action.source}.{action.tool}
            </span>
            <span className="text-xs text-stone-500">
              {action.agent ? `requested by ${action.agent}` : ''} · {relTime(action.created_at)}
            </span>
          </div>
          {action.reason ? <p className="mt-1 text-sm text-stone-700">{action.reason}</p> : null}
          <pre className="mt-2 overflow-auto rounded bg-stone-50 p-2 text-xs">{JSON.stringify(action.args, null, 2)}</pre>
          {action.result ? (
            <pre className={cx('mt-2 max-h-40 overflow-auto rounded p-2 text-xs', action.result.error ? 'bg-red-50 text-critical-ink' : 'bg-green-50 text-good-ink')}>
              {action.result.error ?? JSON.stringify(action.result.value, null, 2)}
            </pre>
          ) : null}
        </div>
        {action.status === 'pending' ? (
          <div className="flex gap-2">
            <Button size="sm" variant="ghost" loading={reject.isPending} onClick={() => reject.mutate()}>
              Reject
            </Button>
            <Button size="sm" variant="primary" icon="check" loading={approve.isPending} onClick={() => approve.mutate()}>
              Approve & run
            </Button>
          </div>
        ) : (
          <span className="rounded bg-stone-100 px-2 py-0.5 text-xs font-medium text-stone-600">{action.status}</span>
        )}
      </div>
      <ErrorNote error={approve.error ?? reject.error} />
    </Card>
  )
}

type ExpRow = { type: keyof Expectation; value: string }

const EXP_TYPES: { key: keyof Expectation; label: string; placeholder: string }[] = [
  { key: 'finding', label: 'reports a finding about', placeholder: 'key or word, e.g. copperleaf' },
  { key: 'no_finding', label: 'reports no finding about', placeholder: 'e.g. brightline' },
  { key: 'mentions', label: 'mentions', placeholder: 'text in the document' },
  { key: 'not_mentions', label: 'does not mention', placeholder: 'text' },
  { key: 'max_tool_calls', label: 'uses at most N tool calls', placeholder: '40' },
  { key: 'judge', label: 'a reviewer model agrees that', placeholder: 'every finding has a concrete next step' },
]

function SaveCaseModal({ run, onClose }: { run: RunDetail; onClose: () => void }) {
  const [title, setTitle] = useState(`${run.agent_name}: ${run.summary ?? 'expected output'}`.slice(0, 120))
  const [rows, setRows] = useState<ExpRow[]>(() => {
    const out: ExpRow[] = run.findings.filter((f) => f.state !== 'resolved').map((f) => ({ type: 'finding', value: f.key }))
    return out.length ? out : [{ type: 'mentions', value: '' }]
  })
  const m = useMutation({
    mutationFn: () => {
      const expect = rows
        .filter((r) => r.value.trim())
        .map((r) => ({ [r.type]: r.type === 'max_tool_calls' ? Number(r.value) : r.value.trim() }) as Expectation)
      return api.saveRunAsCase(run.id, { title, expect })
    },
  })
  return (
    <Modal open onClose={onClose} title="Save as test case">
      {m.isSuccess ? (
        <div className="space-y-3 text-sm">
          <p>
            Saved as <code className="font-mono">{m.data.path}</code>. It replays this run’s recorded source data, so it gives the same answer every time — whenever
            you or an agent change instructions, rules or knowledge, it shows whether the agent still gets this right.
          </p>
          <div className="flex justify-end gap-2">
            <Link to={`/p/${run.project_id}/evals`}>
              <Button variant="primary">Open tests</Button>
            </Link>
          </div>
        </div>
      ) : (
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault()
            m.mutate()
          }}
        >
          <p className="text-sm text-stone-600">The data this run saw is kept. Write down what a good answer must contain — edit the suggestions from this run.</p>
          <Field label="Title">
            <input className={inputCls} value={title} onChange={(e) => setTitle(e.target.value)} required />
          </Field>
          <div className="space-y-2">
            <div className="text-sm font-medium">The agent…</div>
            {rows.map((row, i) => (
              <div key={i} className="flex gap-2">
                <select className={cx(inputCls, 'w-56 shrink-0')} value={row.type} onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, type: e.target.value as keyof Expectation } : x)))}>
                  {EXP_TYPES.map((t) => (
                    <option key={t.key} value={t.key}>
                      {t.label}
                    </option>
                  ))}
                </select>
                <input
                  className={inputCls}
                  value={row.value}
                  placeholder={EXP_TYPES.find((t) => t.key === row.type)?.placeholder}
                  onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, value: e.target.value } : x)))}
                />
                <Button type="button" variant="ghost" icon="trash" aria-label="Remove" onClick={() => setRows(rows.filter((_, j) => j !== i))} />
              </div>
            ))}
            <Button type="button" size="sm" icon="plus" onClick={() => setRows([...rows, { type: 'mentions', value: '' }])}>
              Add expectation
            </Button>
          </div>
          <ErrorNote error={m.error} />
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" loading={m.isPending}>
              Save test
            </Button>
          </div>
        </form>
      )}
    </Modal>
  )
}
