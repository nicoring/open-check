import type { Finding, Step } from './api'

export function cx(...classes: (string | false | null | undefined)[]) {
  return classes.filter(Boolean).join(' ')
}

export const inputCls =
  'block w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-sm text-stone-900 placeholder:text-stone-400 focus:border-sky-600 focus:ring-2 focus:ring-sky-600/20 focus:outline-none'

// ------------------------------------------------------------------ formatting

export function relTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso.endsWith('Z') || iso.includes('+') ? iso : iso + 'Z')
  const s = (Date.now() - d.getTime()) / 1000
  const fut = s < 0
  const a = Math.abs(s)
  const fmt = (n: number, u: string) => (fut ? `in ${n}${u}` : `${n}${u} ago`)
  if (a < 45) return fut ? 'in a moment' : 'just now'
  if (a < 3600) return fmt(Math.round(a / 60), 'm')
  if (a < 86400) return fmt(Math.round(a / 3600), 'h')
  if (a < 86400 * 14) return fmt(Math.round(a / 86400), 'd')
  return shortDate(iso)
}

export function shortDate(iso: string): string {
  const d = new Date(iso.length === 10 ? iso + 'T00:00:00' : iso)
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

export function duration(start: string | null, end: string | null): string {
  if (!start) return '—'
  const ms = new Date(end ?? new Date().toISOString()).getTime() - new Date(start).getTime()
  if (ms < 1000) return `${Math.max(ms, 0)} ms`
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)} s`
  return `${Math.floor(ms / 60_000)}m ${Math.round((ms % 60_000) / 1000)}s`
}

export function compact(n: number | undefined): string {
  if (n === undefined) return '—'
  return Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 }).format(n)
}

export function stepSummary(steps: Step[]): string {
  const tools = steps.filter((s) => s.type === 'tool').length
  const code = steps.filter((s) => s.type === 'code').length
  const ms = steps.filter((s) => s.type !== 'tool').reduce((a, s) => a + (s.duration_ms ?? 0), 0)
  const parts = []
  if (tools) parts.push(`${tools} data call${tools === 1 ? '' : 's'}`)
  if (code) parts.push(`${code} code run${code === 1 ? '' : 's'}`)
  if (ms) parts.push(`${ms} ms`)
  return parts.join(' · ') || `${steps.length} steps`
}

/** Split a run document into markdown and the ```panel blocks it embeds (in order). */
export function splitDocument(doc: string): ({ kind: 'md'; text: string } | { kind: 'panel'; index: number })[] {
  const out: ({ kind: 'md'; text: string } | { kind: 'panel'; index: number })[] = []
  const re = /```panel[ \t]*\n[\s\S]*?\n```/g
  let last = 0
  let index = 0
  for (const m of doc.matchAll(re)) {
    const text = doc.slice(last, m.index)
    if (text.trim()) out.push({ kind: 'md', text })
    out.push({ kind: 'panel', index: index++ })
    last = (m.index ?? 0) + m[0].length
  }
  const rest = doc.slice(last)
  if (rest.trim()) out.push({ kind: 'md', text: rest })
  return out
}

export function slugify(s: string): string {
  return s
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 60)
}

const RANK: Record<string, number> = { critical: 0, high: 1, medium: 2, low: 3, info: 4 }

/** Sort key for findings: severity-like labels first, resolved ones last. */
export function findingRank(f: Finding): number {
  const r = Math.min(...f.labels.map((l) => RANK[l.toLowerCase()] ?? 5), 5)
  return (f.state === 'resolved' ? 10 : 0) + r
}
