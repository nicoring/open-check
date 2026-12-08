import { useQuery } from '@tanstack/react-query'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../api'
import { ChatPanel } from '../components/chat'
import { Button, Card, PageHeader } from '../ui'
import { cx, relTime } from '../lib'
import { useProjectId } from '../hooks'

export function AskPage() {
  const pid = useProjectId()
  const nav = useNavigate()
  const { cid } = useParams()
  const convId = cid ? Number(cid) : null
  const convs = useQuery({ queryKey: ['conversations', pid], queryFn: () => api.conversations(pid) })
  return (
    <div>
      <PageHeader
        title="Ask"
        subtitle="Conversations with the analyst. It can query every source and proposes what it learns to the knowledge base."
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
                {c.insight_key ? ` · ${c.insight_key}` : ''}
              </div>
            </Link>
          ))}
        </div>
        <Card className="h-[70vh] overflow-hidden lg:col-span-3">
          <ChatPanel
            key={convId ?? 'new'}
            conversationId={convId}
            anchor={{ projectId: pid }}
            suggestions={['What needs my attention today?', 'Which customers are close to renewal and unhappy?', 'What do you know about our most important customers?']}
            onCreated={(c) => nav(`/p/${pid}/ask/${c.id}`, { replace: true })}
          />
        </Card>
      </div>
    </div>
  )
}
