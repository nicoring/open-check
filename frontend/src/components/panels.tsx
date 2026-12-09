import { useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import type { Frame, PanelOptions, PanelSpec, ResolvedPanel } from '../api'
import {
  cell,
  formatNumber,
  frameLength,
  pickFields,
  thresholdStatus,
  toSeries,
  toStats,
  toStatusItems,
  withUnit,
  type SeriesData,
  type StatusLevel,
} from '../frames'
import { cx, shortDate } from '../lib'
import { Card, ErrorNote, Icon, type IconName, Markdown } from '../ui'

const SERIES = Array.from({ length: 8 }, (_, i) => `var(--color-series-${i + 1})`)

// ------------------------------------------------------------------ panel shell

const WIDTH: Record<NonNullable<PanelSpec['width']>, string> = {
  full: 'md:col-span-6',
  half: 'md:col-span-3',
  third: 'md:col-span-2',
}

/** Panels laid out on a six-column grid (full / half / third width). */
export function PanelGrid({ panels, render }: { panels: ResolvedPanel[]; render?: (p: ResolvedPanel, i: number) => ReactNode }) {
  return (
    <div className="grid grid-cols-1 gap-4 md:grid-cols-6">
      {panels.map((p, i) => (
        <div key={i} className={cx('min-w-0', WIDTH[p.spec.width ?? 'half'])}>
          {render ? render(p, i) : <PanelCard panel={p} />}
        </div>
      ))}
    </div>
  )
}

export function PanelCard({ panel, actions }: { panel: ResolvedPanel; actions?: ReactNode }) {
  const [view, setView] = useState<'viz' | 'data' | 'query'>('viz')
  const { spec } = panel
  const isText = spec.viz === 'text'
  return (
    <Card className="flex h-full flex-col p-4">
      {spec.title || !isText ? (
        <div className="mb-3 flex items-start justify-between gap-3">
          <div className="min-w-0">
            {spec.title ? <h3 className="text-sm font-semibold text-stone-800">{spec.title}</h3> : null}
            {spec.description ? <p className="text-xs text-stone-500">{spec.description}</p> : null}
          </div>
          <div className="flex shrink-0 items-center gap-2 text-xs text-stone-500">
            {actions}
            {!isText ? (
              <>
                <button className={cx('hover:text-stone-900', view === 'data' && 'font-medium text-stone-900')} onClick={() => setView(view === 'data' ? 'viz' : 'data')}>
                  {view === 'data' ? 'Chart' : 'Data'}
                </button>
                {spec.query ? (
                  <button className={cx('hover:text-stone-900', view === 'query' && 'font-medium text-stone-900')} onClick={() => setView(view === 'query' ? 'viz' : 'query')}>
                    Query
                  </button>
                ) : null}
              </>
            ) : null}
          </div>
        </div>
      ) : null}
      <div className="min-h-0 flex-1">
        {panel.error ? (
          <ErrorNote error={panel.error} />
        ) : view === 'data' ? (
          <FramesTable frames={panel.frames} opts={{}} />
        ) : view === 'query' ? (
          <pre className="overflow-auto rounded-lg bg-stone-50 p-3 text-xs text-stone-700">{JSON.stringify(spec.query, null, 2)}</pre>
        ) : (
          <Viz spec={spec} frames={panel.frames} />
        )}
      </div>
    </Card>
  )
}

export function Viz({ spec, frames }: { spec: PanelSpec; frames: Frame[] }) {
  const opts = spec.options ?? {}
  if (spec.viz === 'text') return <Markdown>{opts.content ?? ''}</Markdown>
  if (!frames.length || frames.every((f) => frameLength(f) === 0)) return <div className="py-6 text-center text-sm text-stone-500">No data</div>
  switch (spec.viz) {
    case 'timeseries':
      return <LineChart data={toSeries(frames, opts)} opts={opts} label={spec.title ?? 'Time series'} />
    case 'bar':
      return <BarChart data={toSeries(frames, opts, 'category')} opts={opts} label={spec.title ?? 'Bar chart'} />
    case 'stat':
      return <StatTiles frames={frames} opts={opts} />
    case 'status':
      return <StatusGrid frames={frames} opts={opts} />
    default:
      return <FramesTable frames={frames} opts={opts} />
  }
}

// ------------------------------------------------------------------ table

export function FramesTable({ frames, opts }: { frames: Frame[]; opts: PanelOptions }) {
  return (
    <div className="space-y-3">
      {frames.map((f, fi) => {
        const fields = pickFields(f, opts)
        const n = frameLength(f)
        return (
          <div key={fi}>
            {frames.length > 1 ? <div className="mb-1 text-xs font-medium text-stone-500">{f.name}</div> : null}
            <div className="max-h-96 overflow-auto rounded-lg border border-stone-200">
              <table className="w-full text-left text-sm">
                <thead className="sticky top-0 border-b border-stone-200 bg-stone-50 text-xs text-stone-500">
                  <tr>
                    {fields.map((c) => (
                      <th key={c.name} className={cx('px-3 py-2 font-medium whitespace-nowrap', c.type === 'number' && 'text-right')}>
                        {c.name}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-stone-100">
                  {Array.from({ length: n }, (_, i) => (
                    <tr key={i}>
                      {fields.map((c) => {
                        const v = cell(c.values[i])
                        return (
                          <td key={c.name} className={cx('px-3 py-1.5 align-top', c.type === 'number' && 'text-right tabular-nums')}>
                            {v === null ? <span className="text-stone-300">—</span> : typeof v === 'number' ? formatNumber(v * (opts.scale ?? 1), opts) : String(v)}
                          </td>
                        )
                      })}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )
      })}
    </div>
  )
}

// ------------------------------------------------------------------ stat

const STATUS_BAR: Record<string, string> = {
  good: 'bg-good',
  warning: 'bg-warning',
  serious: 'bg-serious',
  critical: 'bg-critical',
}

const STATUS_ICON: Record<string, IconName> = { good: 'check', warning: 'eye', serious: 'alert', critical: 'alert' }

export function StatTiles({ frames, opts }: { frames: Frame[]; opts: PanelOptions }) {
  const stats = toStats(frames, opts)
  return (
    <div className="grid grid-cols-[repeat(auto-fit,minmax(9rem,1fr))] gap-3">
      {stats.map((s) => {
        const status = typeof s.value === 'number' ? thresholdStatus(s.value, opts) : null
        return (
          <div key={s.label} className="rounded-lg border border-stone-100 bg-stone-50/60 p-3">
            <div className="truncate text-xs font-medium text-stone-500" title={s.label}>
              {s.label}
            </div>
            <div className="mt-1 truncate text-2xl font-semibold tracking-tight text-stone-900 tabular-nums" title={String(s.value ?? '')}>
              {s.value === null ? '—' : typeof s.value === 'number' ? withUnit(formatNumber(s.value, opts, true), opts.unit) : s.value}
            </div>
            {status ? (
              <div className="mt-1 flex items-center gap-1.5 text-xs text-stone-600">
                <span className={cx('h-1 w-6 rounded-full', STATUS_BAR[status])} aria-hidden="true" />
                <Icon name={STATUS_ICON[status]} className="size-3" />
                {status}
              </div>
            ) : null}
          </div>
        )
      })}
    </div>
  )
}

// ------------------------------------------------------------------ status

const LEVEL: Record<StatusLevel, { label: string; icon: IconName; cls: string; order: number }> = {
  critical: { label: 'Critical', icon: 'alert', cls: 'bg-red-50 text-critical-ink ring-red-200', order: 0 },
  watch: { label: 'Watch', icon: 'eye', cls: 'bg-amber-50 text-warning-ink ring-amber-200', order: 1 },
  unknown: { label: 'Unknown', icon: 'question', cls: 'bg-stone-100 text-stone-600 ring-stone-200', order: 2 },
  good: { label: 'Good', icon: 'check', cls: 'bg-green-50 text-good-ink ring-green-200', order: 3 },
}

export function StatusGrid({ frames, opts }: { frames: Frame[]; opts: PanelOptions }) {
  const items = toStatusItems(frames, opts).sort((a, b) => LEVEL[a.level].order - LEVEL[b.level].order)
  return (
    <div className="grid grid-cols-[repeat(auto-fill,minmax(15rem,1fr))] gap-2">
      {items.map((it, i) => {
        const l = LEVEL[it.level]
        return (
          <div key={`${it.name}-${i}`} className="flex items-start justify-between gap-3 rounded-lg border border-stone-100 bg-stone-50/60 p-3">
            <div className="min-w-0">
              <div className="truncate text-sm font-medium text-stone-900">{it.name}</div>
              {it.note ? (
                <div className="line-clamp-2 text-xs text-stone-500" title={it.note}>
                  {it.note}
                </div>
              ) : null}
            </div>
            <span className={cx('inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium whitespace-nowrap ring-1 ring-inset', l.cls)}>
              <Icon name={l.icon} className="size-3" />
              {it.level === 'unknown' && it.raw ? it.raw : l.label}
            </span>
          </div>
        )
      })}
    </div>
  )
}

// ------------------------------------------------------------------ charts

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null)
  const [width, setWidth] = useState(600)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const ro = new ResizeObserver(([entry]) => setWidth(Math.max(200, entry.contentRect.width)))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  return [ref, width] as const
}

function niceTicks(min: number, max: number, count = 4): number[] {
  if (min === max) return [min]
  const span = max - min
  const step0 = span / count
  const mag = 10 ** Math.floor(Math.log10(step0))
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= count) ?? step0
  const start = Math.floor(min / step) * step
  const ticks = []
  for (let v = start; v <= max + step * 0.5; v += step) ticks.push(Math.round(v * 1e6) / 1e6)
  return ticks
}

function xLabel(x: string): string {
  return /^\d{4}-\d{2}-\d{2}/.test(x) ? shortDate(x.slice(0, 10)) : x
}

function Legend({ data }: { data: SeriesData }) {
  if (data.series.length < 2 && !data.dropped) return null
  return (
    <div className="mb-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-stone-600">
      {data.series.map((s, i) => (
        <span key={s.name} className="inline-flex items-center gap-1.5">
          <span className="h-0.5 w-3 rounded" style={{ background: SERIES[i] }} />
          {s.name}
        </span>
      ))}
      {data.dropped ? <span className="text-stone-400">+{data.dropped} more series (see Data)</span> : null}
    </div>
  )
}

function Tooltip({ left, top, title, rows, unit, opts }: { left: number; top: number; title: string; rows: { name: string; v: number | null; i: number }[]; unit?: string; opts: PanelOptions }) {
  return (
    <div className="pointer-events-none absolute z-10 min-w-32 rounded-lg border border-stone-200 bg-white px-3 py-2 text-xs shadow-lg" style={{ left, top }}>
      <div className="mb-1 font-medium text-stone-900">{title}</div>
      {rows.map((r) => (
        <div key={r.name} className="flex items-center gap-2 text-stone-600">
          <span className="size-2 shrink-0 rounded-full" style={{ background: SERIES[r.i] }} />
          <span className="truncate">{r.name}</span>
          <span className="ml-auto pl-2 font-medium text-stone-900 tabular-nums">{r.v === null ? '—' : withUnit(formatNumber(r.v, opts), unit)}</span>
        </div>
      ))}
    </div>
  )
}

function useYScale(values: number[], height: number, pad: { top: number; bottom: number }) {
  return useMemo(() => {
    const lo = Math.min(0, ...values)
    const hi = Math.max(...values, lo === 0 ? 1 : 0)
    const t = niceTicks(lo, hi)
    const top = Math.max(hi, t[t.length - 1] ?? hi)
    const bottom = Math.min(lo, t[0] ?? lo)
    const y = (v: number) => pad.top + (1 - (v - bottom) / (top - bottom || 1)) * (height - pad.top - pad.bottom)
    return { ticks: t, y }
  }, [values, height, pad.top, pad.bottom])
}

const PAD = { top: 8, right: 12, bottom: 22, left: 44 }

export function LineChart({ data, opts, label, height = 200 }: { data: SeriesData; opts: PanelOptions; label: string; height?: number }) {
  const [ref, width] = useWidth<HTMLDivElement>()
  const [hover, setHover] = useState<number | null>(null)
  const xs = data.x
  const values = useMemo(() => data.series.flatMap((s) => s.values).filter((v): v is number => v !== null), [data])
  const { ticks, y } = useYScale(values, height, PAD)
  if (!xs.length || !data.series.length) return <div className="text-sm text-stone-500">Nothing to plot — no numeric columns.</div>
  const innerW = width - PAD.left - PAD.right
  const x = (i: number) => PAD.left + (xs.length === 1 ? innerW / 2 : (i / (xs.length - 1)) * innerW)
  const hiIdx = opts.highlight_from ? xs.findIndex((t) => t >= opts.highlight_from!) : -1
  const fmt = (v: number) => Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: Math.abs(v) < 10 ? 2 : 1 }).format(v)
  const labelEvery = Math.ceil(xs.length / Math.max(2, Math.floor(innerW / 70)))
  const half = xs.length > 1 ? (x(1) - x(0)) / 2 : 0

  function onMove(e: React.MouseEvent<SVGRectElement>) {
    const rect = e.currentTarget.getBoundingClientRect()
    const i = Math.round(((e.clientX - rect.left) / rect.width) * (xs.length - 1))
    setHover(Math.max(0, Math.min(xs.length - 1, i)))
  }

  return (
    <div ref={ref} className="relative">
      <Legend data={data} />
      <svg width={width} height={height} role="img" aria-label={label} className="block">
        {hiIdx >= 0 ? (
          <g>
            <rect x={x(hiIdx) - (hiIdx > 0 ? half : 0)} y={PAD.top} width={width - PAD.right - x(hiIdx) + (hiIdx > 0 ? half : 0)} height={height - PAD.top - PAD.bottom} fill="#fef2f2" />
            <text x={width - PAD.right - 4} y={PAD.top + 12} textAnchor="end" className="fill-critical-ink text-[10px] font-medium">
              changed
            </text>
          </g>
        ) : null}
        {ticks.map((t) => (
          <g key={t}>
            <line x1={PAD.left} x2={width - PAD.right} y1={y(t)} y2={y(t)} stroke="#e7e5e4" strokeWidth={1} />
            <text x={PAD.left - 6} y={y(t) + 3} textAnchor="end" className="fill-stone-400 text-[10px] tabular-nums">
              {fmt(t)}
            </text>
          </g>
        ))}
        {xs.map((t, i) =>
          (i % labelEvery === 0 && xs.length - 1 - i >= labelEvery / 2) || i === xs.length - 1 ? (
            <text key={t} x={x(i)} y={height - 6} textAnchor={i === xs.length - 1 ? 'end' : i === 0 ? 'start' : 'middle'} className="fill-stone-400 text-[10px]">
              {xLabel(t)}
            </text>
          ) : null,
        )}
        {data.series.map((s, si) => {
          const d = s.values
            .map((v, i) => (v === null ? null : `${x(i)},${y(v)}`))
            .reduce<string[]>((acc, pt, i, arr) => {
              if (pt !== null) acc.push(`${i === 0 || arr[i - 1] === null ? 'M' : 'L'}${pt}`)
              return acc
            }, [])
            .join(' ')
          return <path key={s.name} d={d} fill="none" stroke={SERIES[si]} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
        })}
        {xs.length === 1
          ? data.series.map((s, si) => (s.values[0] === null ? null : <circle key={s.name} cx={x(0)} cy={y(s.values[0])} r={4} fill={SERIES[si]} />))
          : null}
        {hover !== null ? (
          <g>
            <line x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={height - PAD.bottom} stroke="#a8a29e" strokeWidth={1} />
            {data.series.map((s, si) => {
              const v = s.values[hover]
              return v === null ? null : <circle key={s.name} cx={x(hover)} cy={y(v)} r={4} fill={SERIES[si]} stroke="white" strokeWidth={2} />
            })}
          </g>
        ) : null}
        <rect x={PAD.left} y={PAD.top} width={innerW} height={height - PAD.top - PAD.bottom} fill="transparent" onMouseMove={onMove} onMouseLeave={() => setHover(null)} />
      </svg>
      {hover !== null ? (
        <Tooltip
          left={Math.min(x(hover) + 10, width - 170)}
          top={data.series.length > 1 ? 28 : 4}
          title={xs[hover]}
          rows={data.series.map((s, i) => ({ name: s.name, v: s.values[hover] ?? null, i }))}
          unit={opts.unit}
          opts={opts}
        />
      ) : null}
    </div>
  )
}

/** Horizontal bars for categories (readable labels); grouped bars when there are several series. */
export function BarChart({ data, opts, label }: { data: SeriesData; opts: PanelOptions; label: string }) {
  const [ref, width] = useWidth<HTMLDivElement>()
  const [hover, setHover] = useState<number | null>(null)
  const values = data.series.flatMap((s) => s.values).filter((v): v is number => v !== null)
  if (!data.x.length || !data.series.length) return <div className="text-sm text-stone-500">Nothing to plot — no numeric columns.</div>
  const lo = Math.min(0, ...values)
  const hi = Math.max(0, ...values)
  const labelW = Math.min(160, Math.max(60, ...data.x.map((x) => xLabel(x).length * 6.5)))
  const valueW = 64
  const innerW = Math.max(40, width - labelW - valueW - 8)
  const barH = data.series.length > 1 ? 10 : 16
  const groupH = data.series.length * (barH + 2) + 10
  const height = data.x.length * groupH
  const sx = (v: number) => labelW + 8 + ((v - lo) / (hi - lo || 1)) * innerW
  const zero = sx(0)
  return (
    <div ref={ref} className="relative">
      <Legend data={data} />
      <svg width={width} height={height} role="img" aria-label={label} className="block">
        <line x1={zero} x2={zero} y1={0} y2={height} stroke="#c2c2c2" strokeWidth={1} />
        {data.x.map((x, i) => (
          <g key={x} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
            <rect x={0} y={i * groupH} width={width} height={groupH} fill={hover === i ? '#f5f5f4' : 'transparent'} />
            <text x={labelW} y={i * groupH + groupH / 2 + 3} textAnchor="end" className="fill-stone-600 text-[11px]">
              {xLabel(x).length > 24 ? xLabel(x).slice(0, 23) + '…' : xLabel(x)}
            </text>
            {data.series.map((s, si) => {
              const v = s.values[i]
              if (v === null) return null
              const y0 = i * groupH + 5 + si * (barH + 2)
              const x0 = Math.min(zero, sx(v))
              const w = Math.max(1, Math.abs(sx(v) - zero))
              const r = Math.min(4, w / 2, barH / 2)
              // rounded only at the data end, square at the baseline
              const d =
                v >= 0
                  ? `M${x0},${y0} h${w - r} a${r},${r} 0 0 1 ${r},${r} v${barH - 2 * r} a${r},${r} 0 0 1 -${r},${r} h-${w - r} z`
                  : `M${x0 + w},${y0} h-${w - r} a${r},${r} 0 0 0 -${r},${r} v${barH - 2 * r} a${r},${r} 0 0 0 ${r},${r} h${w - r} z`
              return (
                <g key={s.name}>
                  <path d={d} fill={SERIES[si]} />
                  {data.series.length === 1 ? (
                    <text x={sx(Math.max(v, 0)) + 4} y={y0 + barH / 2 + 3.5} className="fill-stone-700 text-[11px] tabular-nums">
                      {withUnit(formatNumber(v, opts, true), opts.unit)}
                    </text>
                  ) : null}
                </g>
              )
            })}
          </g>
        ))}
      </svg>
      {hover !== null && data.series.length > 1 ? (
        <Tooltip
          left={Math.min(labelW + 20, width - 170)}
          top={hover * groupH + groupH + 30}
          title={data.x[hover]}
          rows={data.series.map((s, i) => ({ name: s.name, v: s.values[hover] ?? null, i }))}
          unit={opts.unit}
          opts={opts}
        />
      ) : null}
    </div>
  )
}
