import { useState } from 'react'
import type { RunEvent, Step } from '../api'
import { cx } from '../lib'
import { Icon, type IconName } from '../ui'

const TYPE_ICON: Record<string, IconName> = {
  tool: 'tool',
  code: 'code',
  knowledge: 'book',
  dashboard: 'grid',
  agent: 'bot',
  note: 'sparkle',
  error: 'alert',
}

type AnyStep = (RunEvent | Step) & { id?: number }

export function Trace({ steps, live }: { steps: AnyStep[]; live?: boolean }) {
  if (!steps.length)
    return <div className="text-sm text-stone-500">{live ? 'Waiting for the agent to start…' : 'No steps recorded.'}</div>
  return (
    <ol className="relative space-y-1 border-l border-stone-200 pl-4">
      {steps.map((s, i) => (
        <TraceStep key={s.id ?? i} step={s} />
      ))}
    </ol>
  )
}

function TraceStep({ step }: { step: AnyStep }) {
  const [open, setOpen] = useState(false)
  const data = step.data ?? {}
  const code = typeof data.code === 'string' ? data.code : null
  const error = typeof data.error === 'string' ? data.error : null
  const hasDetail = Object.keys(data).length > 0
  return (
    <li className="relative">
      <span
        className={cx(
          'absolute top-2 -left-[21px] flex size-2.5 items-center justify-center rounded-full ring-4 ring-white',
          step.ok ? 'bg-stone-300' : 'bg-critical',
        )}
      />
      <button
        className="flex w-full items-center gap-2 rounded-md px-2 py-1 text-left text-sm hover:bg-stone-50 disabled:hover:bg-transparent"
        onClick={() => setOpen((v) => !v)}
        disabled={!hasDetail}
      >
        <Icon name={TYPE_ICON[step.type] ?? 'sparkle'} className={cx('size-3.5 shrink-0', step.ok ? 'text-stone-400' : 'text-critical')} />
        <span className={cx('min-w-0 flex-1 truncate', step.type === 'tool' && 'font-mono text-[13px]', !step.ok && 'text-critical-ink')}>
          {step.title}
        </span>
        {step.duration_ms !== null ? <span className="shrink-0 text-xs tabular-nums text-stone-400">{step.duration_ms} ms</span> : null}
        {hasDetail ? <Icon name="chevron" className={cx('size-3 shrink-0 text-stone-400', open && 'rotate-90')} /> : null}
      </button>
      {open ? (
        <div className="mt-1 mb-2 ml-2 space-y-2">
          {code ? <pre className="max-h-80 overflow-auto rounded-lg bg-stone-900 p-3 text-xs leading-relaxed text-stone-100">{code}</pre> : null}
          {error ? <pre className="overflow-auto rounded-lg bg-red-50 p-3 text-xs whitespace-pre-wrap text-critical-ink">{error}</pre> : null}
          <pre className="max-h-60 overflow-auto rounded-lg bg-stone-50 p-3 text-xs whitespace-pre-wrap text-stone-700">
            {JSON.stringify(
              Object.fromEntries(Object.entries(data).filter(([k]) => k !== 'code' && k !== 'error')),
              null,
              2,
            )}
          </pre>
        </div>
      ) : null}
    </li>
  )
}
