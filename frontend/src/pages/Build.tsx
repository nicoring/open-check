import { useQuery } from '@tanstack/react-query'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api } from '../api'
import { ChatPanel } from '../components/chat'
import { Button, Card, PageHeader } from '../ui'
import { cx, relTime } from '../lib'
import { useProjectId, useSystem } from '../hooks'
import { BUILD_SUGGESTIONS, BUILDER } from '../components/build'

/** The starting point: describe what you want, the setup assistant builds sources and agents. */
export function BuildPage() {
  const pid = useProjectId()
  const nav = useNavigate()
  const sys = useSystem()
  const { cid } = useParams()
  const convId = cid ? Number(cid) : null
  const convs = useQuery({ queryKey: ['conversations', pid], queryFn: () => api.conversations(pid) })
  const mine = convs.data?.filter((c) => c.agent === BUILDER) ?? []
  return (
    <div>
      <PageHeader
        title="Build with AI"
        subtitle="Describe what you want to keep an eye on: who it's for, what they care about and how they'd go about it. The assistant connects the data, tries it, and drafts an agent with a goal and an approach for you to accept."
        actions={
          <Button icon="plus" onClick={() => nav(`/p/${pid}/build`)}>
            Start over
          </Button>
        }
      />
      {sys.data?.demo_mode ? (
        <p className="mb-4 rounded-lg bg-amber-50 px-4 py-2 text-sm text-warning-ink">
          With the offline demo model the assistant only knows the Hacker News example.{' '}
          <Link className="font-medium underline" to={`/p/${pid}/models`}>
            Add a model
          </Link>{' '}
          to build anything else.
        </p>
      ) : null}
      <div className="grid gap-6 lg:grid-cols-4">
        <Card className="flex h-[70vh] flex-col overflow-hidden lg:col-span-3">
          <ChatPanel
            key={convId ?? 'new'}
            conversationId={convId}
            anchor={{ projectId: pid, agent: BUILDER, title: 'Setup' }}
            intro="Tell me what you want an agent to do. I'll find or connect the data, check that it works, and draft the agent."
            placeholder="e.g. Every morning, tell me which of our customers…"
            suggestions={BUILD_SUGGESTIONS}
            onCreated={(c) => nav(`/p/${pid}/build/${c.id}`, { replace: true })}
          />
        </Card>
        <div className="space-y-1">
          <div className="px-3 pb-1 text-xs font-semibold uppercase tracking-wider text-stone-500">Earlier</div>
          {mine.length === 0 ? <p className="px-3 text-sm text-stone-500">Nothing yet.</p> : null}
          {mine.map((c) => (
            <Link
              key={c.id}
              to={`/p/${pid}/build/${c.id}`}
              className={cx('block rounded-lg px-3 py-2 text-sm hover:bg-white', c.id === convId && 'bg-white shadow-xs ring-1 ring-stone-200')}
            >
              <div className="truncate font-medium">{c.title}</div>
              <div className="text-xs text-stone-500">{relTime(c.created_at)}</div>
            </Link>
          ))}
        </div>
      </div>
    </div>
  )
}
