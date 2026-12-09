import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from '../api'
import { ProposalCard } from '../components/proposals'
import { Card, EmptyState, Loading, PageHeader, SectionTitle } from '../ui'
import { cx } from '../lib'
import { useProjectId } from '../hooks'
import { ActionCard } from '../components/actions'

export function ReviewPage() {
  const pid = useProjectId()
  const [showResolved, setShowResolved] = useState(false)
  const pending = useQuery({ queryKey: ['proposals', pid, 'pending'], queryFn: () => api.proposals(pid), refetchInterval: 5000 })
  const resolved = useQuery({ queryKey: ['proposals', pid, 'all'], queryFn: () => api.proposals(pid, 'all'), enabled: showResolved })
  const actions = useQuery({ queryKey: ['actions', pid], queryFn: () => api.actions(pid), refetchInterval: 5000 })
  const pendingActions = actions.data?.filter((a) => a.status === 'pending') ?? []
  const empty = !pending.isLoading && !pending.data?.length && !pendingActions.length
  return (
    <div className="max-w-4xl">
      <PageHeader
        title="Review"
        subtitle="What agents want to change or do, waiting for you. Run the tests on a change to see whether it helps or breaks something before you accept it."
      />
      {pending.isLoading ? <Loading /> : null}
      {empty ? (
        <EmptyState icon="inbox" title="Nothing waiting">
          Agents propose changes to facts, rules, playbooks, dashboards and their own instructions as they learn. Tool calls on sources set to “ask” pause their run and wait here for your approval too.
        </EmptyState>
      ) : null}
      {pendingActions.length ? (
        <section className="mb-8 space-y-2">
          <SectionTitle>Actions waiting for approval</SectionTitle>
          {pendingActions.map((a) => (
            <ActionCard key={a.id} action={a} projectId={pid} />
          ))}
        </section>
      ) : null}
      {pending.data?.length ? (
        <section className="mb-8 space-y-3">
          <SectionTitle>Proposed changes</SectionTitle>
          {pending.data.map((p) => (
            <ProposalCard key={p.id} proposal={p} projectId={pid} />
          ))}
        </section>
      ) : null}
      <button className="mt-4 text-sm text-stone-600 hover:underline" onClick={() => setShowResolved((v) => !v)}>
        {showResolved ? 'Hide decided' : 'Show decided changes and actions'}
      </button>
      {showResolved ? (
        <div className="mt-4 space-y-3">
          {resolved.data
            ?.filter((p) => p.status !== 'pending')
            .map((p) => (
              <ProposalCard key={p.id} proposal={p} projectId={pid} compact />
            ))}
          {actions.data
            ?.filter((a) => a.status !== 'pending')
            .map((a) => (
              <ActionCard key={a.id} action={a} projectId={pid} />
            ))}
          {resolved.data && !resolved.data.some((p) => p.status !== 'pending') ? <Card className={cx('p-4 text-sm text-stone-500')}>No decided changes yet.</Card> : null}
        </div>
      ) : null}
    </div>
  )
}
