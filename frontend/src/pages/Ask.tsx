import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../api'
import { ChatPanel } from '../components/chat'
import { Button, Card, PageHeader } from '../ui'
import { cx, inputCls, relTime } from '../lib'
import { useProjectId } from '../hooks'

export function AskPage() {
  const pid = useProjectId()
  const nav = useNavigate()
  const { cid } = useParams()
  const convId = cid ? Number(cid) : null
  const convs = useQuery({ queryKey: ['conversations', pid], queryFn: () => api.conversations(pid) })
  const agents = useQuery({ queryKey: ['agents', pid], queryFn: () => api.agents(pid) })
  const [agent, setAgent] = useState('')
  const current = convs.data?.find((c) => c.id === convId)
  return (
    <div>
      <PageHeader
        title="Ask"
        subtitle="Talk to any agent. It works with its own tools and knowledge, and when you correct it, it proposes what to remember."
        actions={
          <Button icon="plus" onClick={() => nav(`/p/${pid}/ask`)}>
            New conversation
          </Button>
        }
      />
      <div className="grid gap-6 lg:grid-cols-4">
        <div className="space-y-1 lg:col-span-1">
          {convs.data?.length === 0 ? <p className="text-sm text-stone-500">No conversations yet.</p> : null}
          {convs.data?.map((c) => (
            <Link
              key={c.id}
              to={`/p/${pid}/ask/${c.id}`}
              className={cx('block rounded-lg px-3 py-2 text-sm hover:bg-white', c.id === convId && 'bg-white shadow-xs ring-1 ring-stone-200')}
            >
              <div className="truncate font-medium">{c.title}</div>
              <div className="text-xs text-stone-500">
                {relTime(c.created_at)}
                {' · '}
                {c.agent}
                {c.finding_key ? ` · ${c.finding_key}` : ''}
              </div>
            </Link>
          ))}
        </div>
        <Card className="flex h-[70vh] flex-col overflow-hidden lg:col-span-3">
          <div className="flex items-center gap-2 border-b border-stone-200 px-4 py-2 text-sm">
            <span className="text-stone-500">Agent</span>
            {convId ? (
              <span className="font-medium">{current?.agent ?? '…'}</span>
            ) : (
              <select className={cx(inputCls, 'w-64 py-1')} value={agent} onChange={(e) => setAgent(e.target.value)}>
                <option value="">Default (analyst)</option>
                {agents.data?.agents.map((a) => (
                  <option key={a.slug} value={a.slug}>
                    {a.name}
                  </option>
                ))}
              </select>
            )}
          </div>
          <div className="min-h-0 flex-1">
          <ChatPanel
            key={`${convId ?? 'new'}-${agent}`}
            conversationId={convId}
            anchor={{ projectId: pid, agent: agent || undefined }}
            suggestions={['What needs my attention today?', 'Which customers are close to renewal and unhappy?', 'What do you know about our most important customers?']}
            onCreated={(c) => nav(`/p/${pid}/ask/${c.id}`, { replace: true })}
          />
          </div>
        </Card>
      </div>
    </div>
  )
}
