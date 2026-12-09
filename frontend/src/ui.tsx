import { type ButtonHTMLAttributes, type ReactNode, useEffect } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { FindingState, Health, RunStatus } from './api'
import { cx, shortDate } from './lib'

// ------------------------------------------------------------------ icons

const ICONS = {
  check: 'M5 12.5l4.5 4.5L19 7.5',
  alert: 'M12 8v5m0 3.5v.01M10.3 3.9L2.6 17.5A2 2 0 004.3 20.5h15.4a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0z',
  x: 'M12 21a9 9 0 100-18 9 9 0 000 18zm-3-12l6 6m0-6l-6 6',
  eye: 'M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12zm10 3a3 3 0 100-6 3 3 0 000 6z',
  question: 'M12 21a9 9 0 100-18 9 9 0 000 18zm-2.5-11.5a2.5 2.5 0 114 2c-.9.6-1.5 1.1-1.5 2.5m0 3v.01',
  play: 'M7 5v14l11-7z',
  book: 'M4 5a2 2 0 012-2h13v16H6a2 2 0 00-2 2V5zm0 14a2 2 0 012-2h13',
  chat: 'M4 5h16v11H9l-5 4V5z',
  plug: 'M9 3v5m6-5v5M6 8h12v3a6 6 0 01-12 0V8zm6 9v4',
  flow: 'M5 6h6v4H5zM13 14h6v4h-6zM8 10v4a2 2 0 002 2h3',
  pulse: 'M3 12h4l3-7 4 14 3-7h4',
  home: 'M4 11l8-7 8 7v9H4z',
  sparkle: 'M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z',
  thumbUp: 'M7 11v9H4v-9h3zm0 0l4-8a2 2 0 012 2v4h5a2 2 0 012 2.3l-1.2 6A2 2 0 0116.8 20H7',
  thumbDown: 'M17 13V4h3v9h-3zm0 0l-4 8a2 2 0 01-2-2v-4H6a2 2 0 01-2-2.3l1.2-6A2 2 0 017.2 4H17',
  close: 'M6 6l12 12M18 6L6 18',
  arrowRight: 'M5 12h14m-5-5l5 5-5 5',
  chevron: 'M9 6l6 6-6 6',
  trash: 'M5 7h14M10 11v6m4-6v6M6 7l1 13h10l1-13M9 7V4h6v3',
  edit: 'M4 20h4L19 9l-4-4L4 16v4z',
  history: 'M4 12a8 8 0 108-8 8.3 8.3 0 00-6 2.7M4 4v4h4m4-1v5l3 2',
  plus: 'M12 5v14M5 12h14',
  send: 'M4 12l16-8-6 16-2-6-8-2z',
  code: 'M8 8l-4 4 4 4m8-8l4 4-4 4m-5 3l2-14',
  tool: 'M14 6a4 4 0 00-5.3 5L3 16.7 7.3 21l5.7-5.7A4 4 0 0018 10l-3 1-2-2 1-3z',
  clock: 'M12 21a9 9 0 100-18 9 9 0 000 18zm0-13v5l3 2',
  grid: 'M4 4h7v7H4zM13 4h7v4h-7zM13 10h7v10h-7zM4 13h7v7H4z',
  bot: 'M12 4v3M7 7h10a3 3 0 013 3v6a3 3 0 01-3 3H7a3 3 0 01-3-3v-6a3 3 0 013-3zm2 5v1m6-1v1m-6 3h6',
  beaker: 'M9 3h6M10 3v6l-5 9a2 2 0 002 3h10a2 2 0 002-3l-5-9V3M7.5 14h9',
  shield: 'M12 3l8 3v6c0 4.5-3.4 8.3-8 9-4.6-.7-8-4.5-8-9V6l8-3z',
  file: 'M6 3h8l4 4v14H6zM14 3v4h4',
  bolt: 'M13 3L5 14h6l-1 7 8-11h-6l1-7z',
  inbox: 'M4 13l3-8h10l3 8v6H4v-6zm0 0h5l1 2h4l1-2h5',
  comment: 'M4 5h16v11h-7l-5 4v-4H4V5zm4 4h8m-8 3h5',
} as const

export type IconName = keyof typeof ICONS

export function Icon({ name, className = 'size-4' }: { name: IconName; className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      aria-hidden="true"
    >
      <path d={ICONS[name]} />
    </svg>
  )
}

// ------------------------------------------------------------------ status

const HEALTH: Record<Health, { label: string; icon: IconName; cls: string; dot: string }> = {
  good: { label: 'Healthy', icon: 'check', cls: 'bg-green-50 text-good-ink ring-green-200', dot: 'bg-good' },
  watch: { label: 'Watch', icon: 'eye', cls: 'bg-amber-50 text-warning-ink ring-amber-200', dot: 'bg-warning' },
  critical: { label: 'Needs action', icon: 'alert', cls: 'bg-red-50 text-critical-ink ring-red-200', dot: 'bg-critical' },
  unknown: { label: 'Unknown', icon: 'question', cls: 'bg-stone-100 text-stone-600 ring-stone-200', dot: 'bg-stone-400' },
}

export function HealthBadge({ health, size = 'md' }: { health: Health; size?: 'sm' | 'md' | 'lg' }) {
  const h = HEALTH[health] ?? HEALTH.unknown
  return (
    <span
      className={cx(
        'inline-flex items-center gap-1.5 rounded-full font-medium ring-1 ring-inset whitespace-nowrap',
        h.cls,
        size === 'sm' && 'px-2 py-0.5 text-xs',
        size === 'md' && 'px-2.5 py-1 text-xs',
        size === 'lg' && 'px-3 py-1.5 text-sm',
      )}
    >
      <Icon name={h.icon} className={size === 'lg' ? 'size-4' : 'size-3.5'} />
      {h.label}
    </span>
  )
}

export function HealthDot({ health }: { health: Health }) {
  return <span className={cx('inline-block size-2 rounded-full', (HEALTH[health] ?? HEALTH.unknown).dot)} />
}

const LABEL_STYLE: Record<string, string> = {
  critical: 'bg-critical text-white',
  high: 'bg-red-100 text-critical-ink',
  medium: 'bg-orange-100 text-serious-ink',
  low: 'bg-amber-50 text-warning-ink',
  info: 'bg-stone-100 text-stone-600',
}

/** A free-form label; the conventional severity words get severity styling (with an icon, never color alone). */
export function LabelChip({ label }: { label: string }) {
  const sev = LABEL_STYLE[label.toLowerCase()]
  if (sev)
    return (
      <span className={cx('inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[11px] font-semibold uppercase tracking-wide', sev)}>
        <Icon name={label === 'critical' || label === 'high' ? 'alert' : label === 'info' ? 'question' : 'eye'} className="size-3" />
        {label}
      </span>
    )
  return <span className="rounded-md bg-stone-100 px-1.5 py-0.5 text-[11px] font-medium text-stone-600">{label}</span>
}

export function StateChip({ state, since }: { state: FindingState; since?: string }) {
  if (state === 'new')
    return <span className="rounded-md bg-sky-100 px-1.5 py-0.5 text-[11px] font-semibold text-sky-800">NEW</span>
  if (state === 'resolved')
    return (
      <span className="inline-flex items-center gap-1 rounded-md bg-green-50 px-1.5 py-0.5 text-[11px] font-semibold text-good-ink">
        <Icon name="check" className="size-3" /> RESOLVED
      </span>
    )
  return (
    <span className="rounded-md bg-stone-100 px-1.5 py-0.5 text-[11px] font-medium text-stone-600">
      Ongoing{since ? ` since ${shortDate(since)}` : ''}
    </span>
  )
}

const RUN_STATUS: Record<RunStatus, string> = {
  queued: 'bg-stone-100 text-stone-600',
  running: 'bg-sky-100 text-sky-800',
  waiting: 'bg-amber-100 text-amber-900',
  succeeded: 'bg-green-50 text-good-ink',
  failed: 'bg-red-50 text-critical-ink',
}

export function RunStatusBadge({ status }: { status: RunStatus }) {
  return (
    <span className={cx('inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs font-medium', RUN_STATUS[status])}>
      {status === 'running' || status === 'queued' ? <Spinner className="size-3" /> : null}
      {status === 'waiting' ? <Icon name="shield" className="size-3" /> : null}
      {status === 'waiting' ? 'waiting for approval' : status}
    </span>
  )
}

// ------------------------------------------------------------------ layout bits

export function Card({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cx('rounded-xl border border-stone-200 bg-white shadow-xs', className)}>{children}</div>
}

export function SectionTitle({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="mb-3 flex items-center justify-between gap-4">
      <h2 className="text-xs font-semibold uppercase tracking-wider text-stone-500">{children}</h2>
      {action}
    </div>
  )
}

export function PageHeader({ title, subtitle, actions }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
      <div className="min-w-0">
        <h1 className="text-2xl font-semibold tracking-tight text-stone-900">{title}</h1>
        {subtitle ? <div className="mt-1 text-sm text-stone-500">{subtitle}</div> : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  )
}

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: 'primary' | 'secondary' | 'ghost' | 'danger'
  size?: 'sm' | 'md'
  icon?: IconName
  loading?: boolean
}

export function Button({ variant = 'secondary', size = 'md', icon, loading, className, children, disabled, ...rest }: ButtonProps) {
  return (
    <button
      {...rest}
      disabled={disabled || loading}
      className={cx(
        'inline-flex items-center justify-center gap-1.5 rounded-lg font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-sky-600 disabled:cursor-not-allowed disabled:opacity-50',
        size === 'sm' ? 'px-2.5 py-1 text-xs' : 'px-3.5 py-2 text-sm',
        variant === 'primary' && 'bg-stone-900 text-white hover:bg-stone-700',
        variant === 'secondary' && 'border border-stone-300 bg-white text-stone-800 hover:bg-stone-50',
        variant === 'ghost' && 'text-stone-600 hover:bg-stone-100 hover:text-stone-900',
        variant === 'danger' && 'border border-red-200 bg-white text-critical-ink hover:bg-red-50',
        className,
      )}
    >
      {loading ? <Spinner className="size-3.5" /> : icon ? <Icon name={icon} className="size-3.5" /> : null}
      {children}
    </button>
  )
}

export function Spinner({ className = 'size-4' }: { className?: string }) {
  return (
    <svg className={cx('animate-spin', className)} viewBox="0 0 24 24" fill="none" aria-label="Loading">
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity="0.25" strokeWidth="3" />
      <path d="M21 12a9 9 0 00-9-9" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
    </svg>
  )
}

export function Loading({ label = 'Loading…' }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 p-8 text-sm text-stone-500">
      <Spinner /> {label}
    </div>
  )
}

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null
  return (
    <div className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-critical-ink" role="alert">
      <Icon name="alert" className="mt-0.5 size-4 shrink-0" />
      <span>{error instanceof Error ? error.message : String(error)}</span>
    </div>
  )
}

export function EmptyState({ icon, title, children, action }: { icon: IconName; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center rounded-xl border border-dashed border-stone-300 bg-white px-6 py-12 text-center">
      <div className="mb-3 rounded-full bg-stone-100 p-3 text-stone-500">
        <Icon name={icon} className="size-6" />
      </div>
      <h3 className="font-semibold text-stone-900">{title}</h3>
      {children ? <div className="mt-1 max-w-md text-sm text-stone-500">{children}</div> : null}
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  )
}

export function Field({ label, hint, children }: { label: string; hint?: ReactNode; children: ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1 block text-sm font-medium text-stone-800">{label}</span>
      {children}
      {hint ? <span className="mt-1 block text-xs text-stone-500">{hint}</span> : null}
    </label>
  )
}

export function Markdown({ children, className }: { children: string; className?: string }) {
  return (
    <div className={cx('prose prose-sm prose-stone max-w-none prose-headings:font-semibold prose-a:text-sky-700', className)}>
      <ReactMarkdown remarkPlugins={[remarkGfm]}>{children}</ReactMarkdown>
    </div>
  )
}

export function Drawer({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode }) {
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])
  if (!open) return null
  return (
    <div className="fixed inset-0 z-40 flex justify-end" role="dialog" aria-modal="true">
      <div className="absolute inset-0 bg-stone-900/20" onClick={onClose} />
      <div className="relative flex h-full w-full max-w-xl flex-col bg-white shadow-2xl">
        <div className="flex items-center justify-between gap-3 border-b border-stone-200 px-5 py-3">
          <div className="min-w-0 font-semibold">{title}</div>
          <Button variant="ghost" size="sm" icon="close" onClick={onClose} aria-label="Close" />
        </div>
        <div className="min-h-0 flex-1">{children}</div>
      </div>
    </div>
  )
}

export function Modal({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: string; children: ReactNode }) {
  useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])
  if (!open) return null
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto p-4 pt-[8vh]" role="dialog" aria-modal="true">
      <div className="fixed inset-0 bg-stone-900/30" onClick={onClose} />
      <div className="relative w-full max-w-2xl rounded-2xl bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-stone-200 px-6 py-4">
          <h2 className="text-lg font-semibold">{title}</h2>
          <Button variant="ghost" size="sm" icon="close" onClick={onClose} aria-label="Close" />
        </div>
        <div className="p-6">{children}</div>
      </div>
    </div>
  )
}
