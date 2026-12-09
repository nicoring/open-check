// Turning data frames (columns of typed values, as the backend returns them) into what each visualization draws.

import type { Frame, FrameField, PanelOptions } from './api'

export type Cell = string | number | boolean | null

export function cell(v: unknown): Cell {
  if (v === null || v === undefined) return null
  if (typeof v === 'string' || typeof v === 'number' || typeof v === 'boolean') return v
  return JSON.stringify(v)
}

export function frameLength(f: Frame): number {
  return Math.max(0, ...f.fields.map((x) => x.values.length))
}

/** Columns to show: `options.fields` (in that order) when given, else all. */
export function pickFields(f: Frame, opts: PanelOptions): FrameField[] {
  if (!opts.fields?.length) return f.fields
  return opts.fields.map((n) => f.fields.find((x) => x.name === n)).filter((x): x is FrameField => !!x)
}

export function toNumber(v: unknown): number | null {
  if (typeof v === 'number') return Number.isFinite(v) ? v : null
  if (typeof v === 'boolean') return v ? 1 : 0
  if (typeof v === 'string' && v.trim() !== '' && !Number.isNaN(Number(v))) return Number(v)
  return null
}

function isTimeField(f: FrameField): boolean {
  return f.type === 'time' || /^(date|day|time|timestamp|t|ts|week|month|period)$/i.test(f.name)
}

export interface Series {
  name: string
  values: (number | null)[]
}

export interface SeriesData {
  x: string[]
  xIsTime: boolean
  series: Series[]
  /** series dropped because there were more than the palette can tell apart */
  dropped: number
}

export const MAX_SERIES = 8

/**
 * Series for line and bar charts. The x axis is the first time field (or the first string field);
 * every numeric field becomes a series — or, with `series_by`, one series per distinct value of that
 * field. Several frames are merged on x, named after the frame when they would collide.
 */
export function toSeries(frames: Frame[], opts: PanelOptions, prefer: 'time' | 'category' = 'time'): SeriesData {
  const scale = opts.scale ?? 1
  const xs: string[] = []
  const xIndex = new Map<string, number>()
  const byName = new Map<string, Map<string, number | null>>()
  let xIsTime = true
  const addX = (x: string) => {
    if (!xIndex.has(x)) {
      xIndex.set(x, xs.length)
      xs.push(x)
    }
  }
  for (const f of frames) {
    const fields = pickFields(f, opts)
    const all = f.fields
    // the x axis comes from the chosen fields when `fields` is set; bars prefer a category, lines a time
    const pool = opts.fields?.length ? fields : all
    const time = pool.find(isTimeField)
    const category = pool.find((x) => x.type === 'string' && !isTimeField(x) && x.name !== opts.series_by)
    const xField = prefer === 'category' ? (category ?? time) : (time ?? category)
    if (!xField) continue
    if (!isTimeField(xField)) xIsTime = false
    const groupField = opts.series_by ? all.find((x) => x.name === opts.series_by) : undefined
    const numeric = fields.filter((x) => x !== xField && x !== groupField && x.type === 'number')
    const n = frameLength(f)
    for (let i = 0; i < n; i++) {
      const x = String(xField.values[i] ?? '')
      addX(x)
      for (const nf of numeric) {
        const base = groupField ? String(groupField.values[i] ?? '—') : nf.name
        const name = groupField && numeric.length > 1 ? `${base} · ${nf.name}` : frames.length > 1 && !groupField ? `${f.name} · ${base}` : base
        const v = toNumber(nf.values[i])
        if (!byName.has(name)) byName.set(name, new Map())
        byName.get(name)!.set(x, v === null ? null : v * scale)
      }
    }
  }
  if (xIsTime) {
    const order = [...xs].sort()
    xs.splice(0, xs.length, ...order)
  }
  const names = [...byName.keys()]
  const series = names.slice(0, MAX_SERIES).map((name) => ({ name, values: xs.map((x) => byName.get(name)!.get(x) ?? null) }))
  return { x: xs, xIsTime, series, dropped: Math.max(0, names.length - MAX_SERIES) }
}

export interface StatValue {
  label: string
  value: number | string | null
}

/** One value per numeric (or string) field, reduced over the rows (last row by default). */
export function toStats(frames: Frame[], opts: PanelOptions): StatValue[] {
  const reduce = opts.reduce ?? 'last'
  const out: StatValue[] = []
  for (const f of frames) {
    for (const field of pickFields(f, opts)) {
      if (isTimeField(field) && frameLength(f) > 1) continue
      const nums = field.values.map(toNumber).filter((v): v is number => v !== null)
      let value: number | string | null
      if (field.type !== 'number' || nums.length === 0) {
        const vals = field.values.filter((v) => v !== null && v !== undefined)
        value = vals.length ? String(reduce === 'first' ? vals[0] : vals[vals.length - 1]) : null
      } else {
        switch (reduce) {
          case 'first':
            value = nums[0]
            break
          case 'sum':
            value = nums.reduce((a, b) => a + b, 0)
            break
          case 'mean':
            value = nums.reduce((a, b) => a + b, 0) / nums.length
            break
          case 'max':
            value = Math.max(...nums)
            break
          case 'min':
            value = Math.min(...nums)
            break
          default:
            value = nums[nums.length - 1]
        }
        value = value * (opts.scale ?? 1)
      }
      out.push({ label: frames.length > 1 && f.name !== 'result' ? `${f.name} · ${field.name}` : field.name, value })
    }
  }
  return out
}

export type StatusLevel = 'good' | 'watch' | 'critical' | 'unknown'

const STATUS_WORDS: Record<string, StatusLevel> = {
  good: 'good',
  ok: 'good',
  healthy: 'good',
  green: 'good',
  pass: 'good',
  passed: 'good',
  up: 'good',
  watch: 'watch',
  warning: 'watch',
  warn: 'watch',
  degraded: 'watch',
  yellow: 'watch',
  amber: 'watch',
  at_risk: 'watch',
  critical: 'critical',
  bad: 'critical',
  error: 'critical',
  red: 'critical',
  down: 'critical',
  failed: 'critical',
  fail: 'critical',
  high: 'critical',
}

export function statusLevel(v: unknown): StatusLevel {
  if (typeof v === 'boolean') return v ? 'good' : 'critical'
  return STATUS_WORDS[String(v ?? '').toLowerCase().replace(/[\s-]+/g, '_')] ?? 'unknown'
}

export interface StatusItem {
  name: string
  level: StatusLevel
  raw: string
  note: string
}

/** Rows as status tiles: the name is the first string field, the status `status_field` (or a field named status/health/state). */
export function toStatusItems(frames: Frame[], opts: PanelOptions): StatusItem[] {
  const items: StatusItem[] = []
  for (const f of frames) {
    const statusField =
      f.fields.find((x) => x.name === opts.status_field) ?? f.fields.find((x) => /^(status|health|state|level)$/i.test(x.name))
    const noteField = f.fields.find((x) => x.name === opts.note_field) ?? f.fields.find((x) => /^(note|reason|detail|summary|message)$/i.test(x.name))
    const nameField = f.fields.find((x) => x !== statusField && x !== noteField && x.type === 'string') ?? f.fields[0]
    const n = frameLength(f)
    for (let i = 0; i < n; i++) {
      const raw = statusField ? statusField.values[i] : null
      items.push({
        name: String(nameField?.values[i] ?? `#${i + 1}`),
        level: statusLevel(raw),
        raw: raw === null || raw === undefined ? '' : String(raw),
        note: noteField ? String(noteField.values[i] ?? '') : '',
      })
    }
  }
  return items
}

export function formatNumber(v: number, opts: PanelOptions, compactLarge = false): string {
  const decimals = opts.decimals
  if (compactLarge && Math.abs(v) >= 10_000)
    return Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: decimals ?? 1 }).format(v)
  return Intl.NumberFormat(undefined, {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals ?? (Math.abs(v) < 10 ? 2 : Math.abs(v) < 1000 ? 1 : 0),
  }).format(v)
}

export function withUnit(text: string, unit: string | undefined): string {
  if (!unit) return text
  if (unit === '$' || unit === '€' || unit === '£') return `${unit}${text}`
  if (unit === '%') return `${text}%`
  return `${text} ${unit}`
}

/** The threshold status of a number: the highest threshold whose value it reaches. */
export function thresholdStatus(v: number | null, opts: PanelOptions): 'good' | 'warning' | 'serious' | 'critical' | null {
  if (v === null || !opts.thresholds?.length) return null
  let hit: ReturnType<typeof thresholdStatus> = null
  for (const t of [...opts.thresholds].sort((a, b) => a.value - b.value)) if (v >= t.value) hit = t.status
  return hit
}

/** Client-side frames for inline data (a list of records, or one record), for previews. */
export function rowsToFrames(data: unknown): Frame[] {
  const rows = Array.isArray(data) ? data : data && typeof data === 'object' ? [data] : [{ value: data }]
  const records: Record<string, unknown>[] = rows.map((r) => (r && typeof r === "object" && !Array.isArray(r) ? (r as Record<string, unknown>) : { value: r }))
  const names = [...new Set(records.flatMap((r) => Object.keys(r)))]
  return [
    {
      name: 'result',
      fields: names.map((name) => {
        const values = records.map((r) => r[name] ?? null)
        const sample = values.find((v) => v !== null)
        const type: FrameField['type'] =
          typeof sample === 'number' ? 'number' : typeof sample === 'boolean' ? 'boolean' : typeof sample === 'string' ? (/^\d{4}-\d{2}-\d{2}/.test(sample) ? 'time' : 'string') : 'other'
        return { name, type, values }
      }),
    },
  ]
}
