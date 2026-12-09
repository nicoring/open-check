import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import { api, type CaseResult, type EvalCase, type EvalRun } from '../api'
import { Button, Card, EmptyState, ErrorNote, Icon, Loading, PageHeader, SectionTitle, Spinner } from '../ui'
import { cx, relTime } from '../lib'
import { useProjectId } from '../hooks'

function Verdict({ passed, small }: { passed: boolean | null | undefined; small?: boolean }) {
  if (passed === undefined) return <span className="text-xs text-stone-400">not run</span>
  const cls = passed === null ? 'bg-stone-100 text-stone-600' : passed ? 'bg-green-50 text-good-ink' : 'bg-red-50 text-critical-ink'
  return (
    <span className={cx('inline-flex items-center gap-1 rounded-md font-medium', small ? 'px-1.5 py-0.5 text-[11px]' : 'px-2 py-0.5 text-xs', cls)}>
      <Icon name={passed === null ? 'question' : passed ? 'check' : 'x'} className="size-3" />
      {passed === null ? 'skipped' : passed ? 'pass' : 'fail'}
    </span>
  )
}

export function EvalsPage() {
  const pid = useProjectId()
  const [params, setParams] = useSearchParams()
  const runId = params.get('run') ? Number(params.get('run')) : null
  const runs = useQuery({
    queryKey: ['eval-runs', pid],
    queryFn: () => api.evalRuns(pid),
    refetchInterval: (q) => (q.state.data?.some((r) => r.status === 'running' || r.status === 'queued') ? 1500 : false),
  })
  return (
    <div>
      <PageHeader
        title="Tests"
        subtitle="Test cases pin down what a good answer is. Each replays the source data recorded in a real run, so results are comparable — run them after changing instructions, rules or knowledge, and on every proposed change."
      />
      <div className="grid gap-8 lg:grid-cols-5">
        <div className="lg:col-span-3">
          {runId ? (
            <EvalRunDetail id={runId} onClose={() => setParams({})} projectId={pid} />
          ) : (
            <EvalCaseList projectId={pid} />
          )}
        </div>
        <aside className="lg:col-span-2">
          <SectionTitle>Test runs</SectionTitle>
          {runs.isLoading ? <Loading /> : null}
          {runs.data?.length === 0 ? <p className="text-sm text-stone-500">No test runs yet.</p> : null}
          <Card className="divide-y divide-stone-100 overflow-hidden">
            {runs.data?.map((r) => (
              <button key={r.id} onClick={() => setParams({ run: String(r.id) })} className={cx('flex w-full items-center gap-3 px-4 py-2.5 text-left text-sm hover:bg-stone-50', r.id === runId && 'bg-stone-50')}>
                <span className="font-medium">#{r.id}</span>
                <span className="min-w-0 flex-1 truncate text-stone-600">
                  {r.proposal_id ? `change #${r.proposal_id}` : `${r.cases.length} case${r.cases.length === 1 ? '' : 's'}`}
                </span>
                <EvalRunStatus run={r} />
                <span className="text-xs text-stone-400">{relTime(r.created_at)}</span>
              </button>
            ))}
          </Card>
        </aside>
      </div>
    </div>
  )
}

function EvalRunStatus({ run }: { run: EvalRun }) {
  if (run.status === 'queued' || run.status === 'running') return <Spinner className="size-3.5" />
  if (run.status === 'failed') return <span className="text-xs text-critical-ink">failed</span>
  const s = run.summary
  if (s.regressions?.length) return <span className="text-xs font-medium text-critical-ink">{s.regressions.length} regressed</span>
  return (
    <span className="text-xs text-stone-600 tabular-nums">
      {s.proposed ?? s.current ?? 0}/{s.total ?? run.cases.length} pass
    </span>
  )
}

/** Test cases, grouped by agent, with their latest result. */
export function EvalCaseList({ projectId, agent }: { projectId: number; agent?: string }) {
  const qc = useQueryClient()
  const [, setParams] = useSearchParams()
  const cases = useQuery({ queryKey: ['evals', projectId, agent], queryFn: () => api.evals(projectId, agent) })
  const run = useMutation({
    mutationFn: (body: { cases?: string[]; agent?: string }) => api.runEvals(projectId, body),
    onSuccess: (r) => {
      void qc.invalidateQueries()
      if (!agent) setParams({ run: String(r.id) })
    },
  })
  if (cases.isLoading) return <Loading />
  if (cases.error) return <ErrorNote error={cases.error} />
  const list = cases.data?.cases ?? []
  const byAgent = new Map<string, EvalCase[]>()
  for (const c of list) byAgent.set(c.agent, [...(byAgent.get(c.agent) ?? []), c])
  return (
    <div className="space-y-6">
      {Object.entries(cases.data?.invalid ?? {}).map(([p, e]) => (
        <ErrorNote key={p} error={`${p} is invalid: ${e}`} />
      ))}
      <ErrorNote error={run.error} />
      {run.isSuccess && agent ? (
        <div className="rounded-lg bg-sky-50 p-3 text-sm text-sky-950">
          Started test run #{run.data.id}.{' '}
          <Link className="underline" to={`/p/${projectId}/evals?run=${run.data.id}`}>
            Watch it
          </Link>
        </div>
      ) : null}
      {list.length === 0 ? (
        <EmptyState icon="beaker" title="No test cases yet">
          Open a run whose output you’d sign off on (or correct) and choose <em>Save as test</em>. The run’s data is kept, and your expectations become the test.
        </EmptyState>
      ) : null}
      {[...byAgent.entries()].map(([a, items]) => (
        <section key={a}>
          <SectionTitle
            action={
              <Button size="sm" icon="play" loading={run.isPending && run.variables?.agent === a} onClick={() => run.mutate({ agent: a })}>
                Run {items.length} test{items.length === 1 ? '' : 's'}
              </Button>
            }
          >
            {agent ? 'Test cases' : <Link to={`/p/${projectId}/agents/${a}?tab=tests`} className="hover:underline">{a}</Link>}
          </SectionTitle>
          <Card className="divide-y divide-stone-100">
            {items.map((c) => (
              <div key={c.path} className="flex items-start gap-3 p-4">
                <div className="pt-0.5">
                  <Verdict passed={c.last ? c.last.passed : undefined} />
                </div>
                <div className="min-w-0 flex-1">
                  <div className="font-medium text-stone-900">{c.title}</div>
                  {c.description ? <div className="text-sm text-stone-600">{c.description}</div> : null}
                  <ul className="mt-1.5 flex flex-wrap gap-1">
                    {c.expect.map((e, i) => {
                      const [k, v] = Object.entries(e)[0] ?? ['', '']
                      const check = c.last?.checks[i]
                      return (
                        <li
                          key={i}
                          className={cx(
                            'rounded px-1.5 py-0.5 text-[11px]',
                            check?.passed === false ? 'bg-red-50 text-critical-ink' : check?.passed ? 'bg-green-50 text-good-ink' : 'bg-stone-100 text-stone-600',
                          )}
                          title={check?.detail}
                        >
                          {k.replace('_', ' ')}: {String(v)}
                        </li>
                      )
                    })}
                  </ul>
                  <div className="mt-1.5 flex flex-wrap gap-x-3 text-xs text-stone-400">
                    <Link className="font-mono hover:underline" to={`/p/${projectId}/workspace?path=${encodeURIComponent(c.path)}`}>
                      {c.path}
                    </Link>
                    {c.snapshot ? <span>replays snapshot #{c.snapshot}</span> : <span className="text-warning-ink">live data (no snapshot)</span>}
                    {c.last ? (
                      <Link className="hover:underline" to={`/p/${projectId}/evals?run=${c.last.eval_run_id}`}>
                        last run {relTime(c.last.at)}
                      </Link>
                    ) : null}
                  </div>
                </div>
                <Button size="sm" variant="ghost" icon="play" aria-label="Run this test" onClick={() => run.mutate({ cases: [c.path] })} />
              </div>
            ))}
          </Card>
        </section>
      ))}
    </div>
  )
}

function EvalRunDetail({ id, projectId, onClose }: { id: number; projectId: number; onClose: () => void }) {
  const run = useQuery({
    queryKey: ['eval-run', id],
    queryFn: () => api.evalRun(id),
    refetchInterval: (q) => (q.state.data && (q.state.data.status === 'done' || q.state.data.status === 'failed') ? false : 1500),
  })
  if (run.isLoading) return <Loading />
  if (run.error) return <ErrorNote error={run.error} />
  const r = run.data!
  const active = r.status === 'queued' || r.status === 'running'
  const byCase = new Map<string, Partial<Record<CaseResult['variant'], CaseResult>>>()
  for (const res of r.results) byCase.set(res.case, { ...(byCase.get(res.case) ?? {}), [res.variant]: res })
  const compare = r.proposal_id !== null
  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">
            Test run #{r.id}
            {compare ? (
              <Link to={`/p/${projectId}/review`} className="ml-2 text-sm font-normal text-sky-700 hover:underline">
                for change #{r.proposal_id}
              </Link>
            ) : null}
          </h2>
          <div className="text-sm text-stone-500">
            {active ? (
              <span className="inline-flex items-center gap-1.5">
                <Spinner className="size-3.5" /> running {r.cases.length} case{r.cases.length === 1 ? '' : 's'}
                {compare ? ' twice — current and proposed' : ''}…
              </span>
            ) : (
              <>
                {r.summary.current ?? 0}/{r.summary.total ?? r.cases.length} pass now
                {compare ? ` · ${r.summary.proposed ?? 0}/${r.summary.total ?? r.cases.length} with the change` : ''}
                {r.summary.regressions?.length ? <span className="font-medium text-critical-ink"> · regressions: {r.summary.regressions.join(', ')}</span> : null}
                {r.summary.improvements?.length ? <span className="text-good-ink"> · fixed: {r.summary.improvements.join(', ')}</span> : null}
              </>
            )}
          </div>
        </div>
        <Button size="sm" variant="ghost" icon="close" onClick={onClose}>
          Back to cases
        </Button>
      </div>
      <ErrorNote error={r.error} />
      {[...byCase.entries()].map(([path, v]) => {
        const first = v.current ?? v.proposed
        return (
          <Card key={path} className="p-4">
            <div className="mb-2 flex items-center justify-between gap-2">
              <div className="min-w-0">
                <div className="font-medium">{first?.title ?? path}</div>
                <div className="font-mono text-xs text-stone-400">{path}</div>
              </div>
            </div>
            <div className={cx('grid gap-3', compare && 'sm:grid-cols-2')}>
              {(['current', 'proposed'] as const)
                .filter((k) => v[k])
                .map((k) => (
                  <VariantResult key={k} label={compare ? (k === 'current' ? 'Now' : 'With the change') : null} res={v[k]!} projectId={projectId} />
                ))}
            </div>
          </Card>
        )
      })}
    </div>
  )
}

function VariantResult({ label, res, projectId }: { label: string | null; res: CaseResult; projectId: number }) {
  return (
    <div className="rounded-lg border border-stone-100 bg-stone-50/60 p-3">
      <div className="mb-2 flex items-center gap-2">
        {label ? <span className="text-xs font-semibold text-stone-600">{label}</span> : null}
        <Verdict passed={res.passed} />
        {res.run_id ? (
          <Link to={`/p/${projectId}/runs/${res.run_id}`} className="ml-auto text-xs text-stone-500 hover:underline">
            run #{res.run_id} →
          </Link>
        ) : null}
      </div>
      {res.error ? <ErrorNote error={res.error} /> : null}
      <ul className="space-y-1">
        {res.checks.map((c, i) => (
          <li key={i} className="flex items-start gap-2 text-xs">
            <Verdict passed={c.passed} small />
            <span className="min-w-0">
              <span className="text-stone-800">{c.expectation}</span>
              {c.detail ? <span className="block text-stone-500">{c.detail}</span> : null}
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}
