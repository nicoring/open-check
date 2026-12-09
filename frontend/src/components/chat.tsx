import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, type ChatMessage, type ConversationDetail } from '../api'
import { Button, ErrorNote, Icon, Markdown, Spinner } from '../ui'
import { ProposalCard } from './proposals'
import { Trace } from './trace'
import { cx, stepSummary } from '../lib'

export interface ChatAnchor {
  projectId: number
  agent?: string
  runId?: number
  findingKey?: string
  title?: string
}

/** Drill-down: a conversation with the agent, optionally anchored on a run / insight. */
export function ChatPanel({
  conversationId,
  anchor,
  suggestions = [],
  onCreated,
  intro,
  placeholder,
}: {
  conversationId: number | null
  anchor: ChatAnchor
  suggestions?: string[]
  onCreated?: (c: ConversationDetail) => void
  intro?: string
  placeholder?: string
}) {
  const qc = useQueryClient()
  const [cid, setCid] = useState<number | null>(conversationId)
  const [draft, setDraft] = useState('')
  const bottom = useRef<HTMLDivElement>(null)

  const conv = useQuery({
    queryKey: ['conversation', cid],
    queryFn: () => api.conversation(cid!),
    enabled: cid !== null,
    refetchInterval: (q) => (q.state.data?.messages.some((m) => m.status === 'pending') ? 800 : false),
  })

  const send = useMutation({
    mutationFn: async (content: string) => {
      if (cid === null) {
        const c = await api.createConversation(anchor.projectId, {
          agent: anchor.agent,
          run_id: anchor.runId,
          finding_key: anchor.findingKey,
          title: anchor.title,
          message: content,
        })
        setCid(c.id)
        onCreated?.(c)
        return c
      }
      return api.sendMessage(cid, content)
    },
    onSuccess: (c) => {
      qc.setQueryData(['conversation', c.id], c)
      void qc.invalidateQueries({ queryKey: ['conversations'] })
      setDraft('')
    },
  })

  const messages = conv.data?.messages ?? []
  const busy = send.isPending || messages.some((m) => m.status === 'pending')
  const lastStatus = messages.at(-1)?.status
  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages.length, lastStatus])
  useEffect(() => {
    if (lastStatus === 'done') {
      for (const key of ['proposals', 'connectors', 'agents']) void qc.invalidateQueries({ queryKey: [key] })
    }
  }, [lastStatus, qc])

  function submit(text: string) {
    const t = text.trim()
    if (!t || busy) return
    send.mutate(t)
  }

  return (
    <div className="flex h-full flex-col">
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
        {messages.length === 0 && !send.isPending ? (
          <div className="py-6 text-center">
            <div className="mx-auto mb-3 w-fit rounded-full bg-stone-100 p-3 text-stone-500">
              <Icon name="chat" className="size-5" />
            </div>
            <p className="text-sm text-stone-600">
              {intro ?? 'Ask the agent to dig deeper. It can query the sources it has access to, and when you correct it, it proposes what to remember.'}
            </p>
            {suggestions.length ? (
              <div className="mt-4 flex flex-col items-center gap-2">
                {suggestions.map((s) => (
                  <button key={s} className="rounded-full border border-stone-200 bg-white px-3 py-1.5 text-sm text-stone-700 hover:bg-stone-50" onClick={() => submit(s)}>
                    {s}
                  </button>
                ))}
              </div>
            ) : null}
          </div>
        ) : null}
        {messages.map((m) => (
          <Message key={m.id} m={m} />
        ))}
        {send.isPending && cid === null ? (
          <div className="flex items-center gap-2 text-sm text-stone-500">
            <Spinner className="size-3.5" /> Starting conversation…
          </div>
        ) : null}
        {conv.data?.proposals.length ? (
          <div className="space-y-2">
            <div className="text-xs font-semibold uppercase tracking-wider text-stone-500">Changes proposed in this conversation</div>
            {conv.data.proposals.map((p) => (
              <ProposalCard key={p.id} proposal={p} compact projectId={anchor.projectId} />
            ))}
          </div>
        ) : null}
        <div ref={bottom} />
      </div>
      <div className="border-t border-stone-200 p-3">
        <ErrorNote error={send.error} />
        <form
          className="flex items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault()
            submit(draft)
          }}
        >
          <textarea
            className="block max-h-40 min-h-[42px] w-full resize-none rounded-lg border border-stone-300 px-3 py-2.5 text-sm focus:border-sky-600 focus:ring-2 focus:ring-sky-600/20 focus:outline-none"
            rows={1}
            placeholder={busy ? 'The agent is working…' : (placeholder ?? 'Ask a question or share context…')}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey) {
                e.preventDefault()
                submit(draft)
              }
            }}
          />
          <Button type="submit" variant="primary" icon="send" disabled={!draft.trim() || busy} aria-label="Send" />
        </form>
        {cid !== null ? (
          <div className="mt-1.5 text-right text-xs text-stone-400">
            <Link className="hover:underline" to={`/p/${anchor.projectId}/${anchor.agent === 'builder' ? 'build' : 'ask'}/${cid}`}>
              Open as full page
            </Link>
          </div>
        ) : null}
      </div>
    </div>
  )
}

function Message({ m }: { m: ChatMessage }) {
  const [showSteps, setShowSteps] = useState(false)
  if (m.role === 'user')
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] rounded-2xl rounded-br-sm bg-stone-900 px-4 py-2.5 text-sm whitespace-pre-wrap text-white">{m.content}</div>
      </div>
    )
  if (m.status === 'pending')
    return (
      <div className="flex items-center gap-2 text-sm text-stone-500">
        <Spinner className="size-3.5" /> Working on it…
      </div>
    )
  return (
    <div className="space-y-1.5">
      <div className={cx('rounded-2xl rounded-bl-sm border px-4 py-3', m.status === 'error' ? 'border-red-200 bg-red-50' : 'border-stone-200 bg-white')}>
        <Markdown>{m.content}</Markdown>
      </div>
      {m.steps.length ? (
        <div>
          <button className="inline-flex items-center gap-1 text-xs text-stone-500 hover:text-stone-800" onClick={() => setShowSteps((v) => !v)}>
            <Icon name="chevron" className={cx('size-3', showSteps && 'rotate-90')} />
            {stepSummary(m.steps)}
          </button>
          {showSteps ? (
            <div className="mt-2">
              <Trace steps={m.steps} />
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  )
}
