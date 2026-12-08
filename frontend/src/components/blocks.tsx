import { useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { Block, Health, KpiItem } from '../api'
import { Card, HealthBadge, Markdown } from '../ui'
import { cx, shortDate } from '../lib'

const SERIES = ['var(--color-series-1)', 'var(--color-series-2)', 'var(--color-series-3)']

export function BlockView({ block }: { block: Block }) {
  switch (block.type) {
    case 'kpis':
      return <KpiRow title={block.title} items={block.items} />
    case 'entities':
      return <EntityGrid title={block.title} items={block.items} />
    case 'timeseries':
      return <TimeseriesCard block={block} />
    case 'table':
      return <TableCard title={block.title} columns={block.columns} rows={block.rows} />
    case 'markdown':
      return (
        <Card className="p-5">
          {block.title ? <BlockTitle>{block.title}</BlockTitle> : null}
          <Markdown>{block.body}</Markdown>
        </Card>
      )
    default:
      return null
  }
}

function BlockTitle({ children }: { children: string }) {
  return <h3 className="mb-3 text-sm font-semibold text-stone-800">{children}</h3>
}

export function KpiRow({ title, items }: { title: string | null; items: KpiItem[] }) {
  return (
    <div>
      {title ? <BlockTitle>{title}</BlockTitle> : null}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {items.map((k) => (
          <Card key={k.label} className="p-4">
            <div className="text-xs font-medium text-stone-500">{k.label}</div>
            <div className="mt-1 text-2xl font-semibold tabular-nums tracking-tight text-stone-900">{k.value}</div>
            {k.delta ? (
              <div
                className={cx(
                  'mt-0.5 text-xs font-medium',
                  k.sentiment === 'good' && 'text-good-ink',
                  k.sentiment === 'bad' && 'text-critical-ink',
                  k.sentiment === 'neutral' && 'text-stone-500',
                )}
              >
                {k.sentiment === 'good' ? '▲ ' : k.sentiment === 'bad' ? '▼ ' : ''}
                {k.delta}
              </div>
            ) : (
              <div
                className={cx(
                  'mt-2 h-1 w-8 rounded-full',
                  k.sentiment === 'good' && 'bg-good',
                  k.sentiment === 'bad' && 'bg-critical',
                  k.sentiment === 'neutral' && 'bg-stone-200',
                )}
                aria-hidden="true"
              />
            )}
          </Card>
        ))}
      </div>
    </div>
  )
}

const HEALTH_ORDER: Record<Health, number> = { critical: 0, watch: 1, unknown: 2, good: 3 }

export function EntityGrid({ title, items }: { title: string; items: { entity: string; health: Health; note: string }[] }) {
  const sorted = [...items].sort((a, b) => HEALTH_ORDER[a.health] - HEALTH_ORDER[b.health])
  return (
    <Card className="p-5">
      <BlockTitle>{title}</BlockTitle>
      <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
        {sorted.map((it) => (
          <div key={it.entity} className="flex items-start justify-between gap-3 rounded-lg border border-stone-100 bg-stone-50/60 p-3">
            <div className="min-w-0">
              <div className="truncate text-sm font-medium text-stone-900">{it.entity}</div>
              <div className="truncate text-xs text-stone-500" title={it.note}>
                {it.note}
              </div>
            </div>
            <HealthBadge health={it.health} size="sm" />
          </div>
        ))}
      </div>
    </Card>
  )
}

export function TableCard({ title, columns, rows }: { title: string; columns: string[]; rows: (string | number | null)[][] }) {
  return (
    <Card className="overflow-hidden">
      <div className="px-5 pt-5">
        <BlockTitle>{title}</BlockTitle>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="border-y border-stone-200 bg-stone-50 text-xs text-stone-500">
            <tr>
              {columns.map((c) => (
                <th key={c} className="px-5 py-2 font-medium">
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-stone-100">
            {rows.map((r, i) => (
              <tr key={i}>
                {r.map((cell, j) => (
                  <td key={j} className={cx('px-5 py-2 align-top', typeof cell === 'number' && 'tabular-nums')}>
                    {cell ?? '—'}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  )
}

// ------------------------------------------------------------------ time series

type TS = Extract<Block, { type: 'timeseries' }>

function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null)
  const [width, setWidth] = useState(600)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const ro = new ResizeObserver(([entry]) => setWidth(Math.max(240, entry.contentRect.width)))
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

export function TimeseriesCard({ block }: { block: TS }) {
  const [showTable, setShowTable] = useState(false)
  return (
    <Card className="p-5">
      <div className="mb-3 flex items-start justify-between gap-3">
        <h3 className="text-sm font-semibold text-stone-800">{block.title}</h3>
        <button className="shrink-0 text-xs text-stone-500 underline-offset-2 hover:underline" onClick={() => setShowTable((v) => !v)}>
          {showTable ? 'Show chart' : 'Show data'}
        </button>
      </div>
      {showTable ? (
        <TableCard
          title="Data"
          columns={['Date', ...block.series.map((s) => s.name)]}
          rows={block.series[0]?.points.map((p, i) => [p.t, ...block.series.map((s) => s.points[i]?.v ?? null)]) ?? []}
        />
      ) : (
        <LineChart block={block} />
      )}
    </Card>
  )
}

export function LineChart({ block, height = 200 }: { block: TS; height?: number }) {
  const [ref, width] = useWidth<HTMLDivElement>()
  const [hover, setHover] = useState<number | null>(null)
  const xs = block.series[0]?.points.map((p) => p.t) ?? []
  const values = block.series.flatMap((s) => s.points.map((p) => p.v)).filter((v): v is number => v !== null)
  const pad = { top: 8, right: 12, bottom: 22, left: 40 }
  const { ticks, y } = useMemo(() => {
    const lo = Math.min(0, ...values)
    const hi = Math.max(...values, 1)
    const t = niceTicks(lo, hi)
    const top = Math.max(hi, t[t.length - 1] ?? hi)
    const bottom = Math.min(lo, t[0] ?? lo)
    const scale = (v: number) => pad.top + (1 - (v - bottom) / (top - bottom || 1)) * (height - pad.top - pad.bottom)
    return { ticks: t, y: scale }
  }, [values, height, pad.top, pad.bottom])
  if (xs.length === 0) return <div className="text-sm text-stone-500">No data</div>
  const innerW = width - pad.left - pad.right
  const x = (i: number) => pad.left + (xs.length === 1 ? innerW / 2 : (i / (xs.length - 1)) * innerW)
  const hiIdx = block.highlight_from ? xs.indexOf(block.highlight_from) : -1
  const fmt = (v: number) => Intl.NumberFormat(undefined, { notation: 'compact', maximumFractionDigits: 1 }).format(v)
  const labelEvery = Math.ceil(xs.length / Math.max(2, Math.floor(innerW / 70)))

  function onMove(e: React.MouseEvent<SVGRectElement>) {
    const rect = e.currentTarget.getBoundingClientRect()
    const px = e.clientX - rect.left
    const i = Math.round((px / rect.width) * (xs.length - 1))
    setHover(Math.max(0, Math.min(xs.length - 1, i)))
  }

  return (
    <div ref={ref} className="relative">
      {block.series.length > 1 ? (
        <div className="mb-2 flex flex-wrap gap-4 text-xs text-stone-600">
          {block.series.map((s, i) => (
            <span key={s.name} className="inline-flex items-center gap-1.5">
              <span className="h-0.5 w-3 rounded" style={{ background: SERIES[i % SERIES.length] }} />
              {s.name}
            </span>
          ))}
        </div>
      ) : null}
      <svg width={width} height={height} role="img" aria-label={block.title} className="block">
        {hiIdx >= 0 ? (
          <g>
            <rect x={x(hiIdx) - (hiIdx > 0 ? (x(1) - x(0)) / 2 : 0)} y={pad.top} width={width - pad.right - x(hiIdx) + (hiIdx > 0 ? (x(1) - x(0)) / 2 : 0)} height={height - pad.top - pad.bottom} fill="#fef2f2" />
            <text x={width - pad.right - 4} y={pad.top + 12} textAnchor="end" className="fill-critical-ink text-[10px] font-medium">
              changed
            </text>
          </g>
        ) : null}
        {ticks.map((t) => (
          <g key={t}>
            <line x1={pad.left} x2={width - pad.right} y1={y(t)} y2={y(t)} stroke="#e7e5e4" strokeWidth={1} />
            <text x={pad.left - 6} y={y(t) + 3} textAnchor="end" className="fill-stone-400 text-[10px] tabular-nums">
              {fmt(t)}
            </text>
          </g>
        ))}
        {xs.map((t, i) =>
          (i % labelEvery === 0 && xs.length - 1 - i >= labelEvery / 2) || i === xs.length - 1 ? (
            <text
              key={t}
              x={x(i)}
              y={height - 6}
              textAnchor={i === xs.length - 1 ? 'end' : i === 0 ? 'start' : 'middle'}
              className="fill-stone-400 text-[10px]"
            >
              {/^\d{4}-\d{2}-\d{2}/.test(t) ? shortDate(t.slice(0, 10)) : t}
            </text>
          ) : null,
        )}
        {block.series.map((s, si) => {
          const d = s.points
            .map((p, i) => (p.v === null ? null : `${x(i)},${y(p.v)}`))
            .reduce<string[]>((acc, pt, i, arr) => {
              if (pt === null) return acc
              acc.push(`${i === 0 || arr[i - 1] === null ? 'M' : 'L'}${pt}`)
              return acc
            }, [])
            .join(' ')
          return <path key={s.name} d={d} fill="none" stroke={SERIES[si % SERIES.length]} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
        })}
        {hover !== null ? (
          <g>
            <line x1={x(hover)} x2={x(hover)} y1={pad.top} y2={height - pad.bottom} stroke="#a8a29e" strokeWidth={1} />
            {block.series.map((s, si) => {
              const v = s.points[hover]?.v
              return v === null || v === undefined ? null : (
                <circle key={s.name} cx={x(hover)} cy={y(v)} r={4} fill={SERIES[si % SERIES.length]} stroke="white" strokeWidth={2} />
              )
            })}
          </g>
        ) : null}
        <rect
          x={pad.left}
          y={pad.top}
          width={innerW}
          height={height - pad.top - pad.bottom}
          fill="transparent"
          onMouseMove={onMove}
          onMouseLeave={() => setHover(null)}
        />
      </svg>
      {hover !== null ? (
        <div
          className="pointer-events-none absolute z-10 rounded-lg border border-stone-200 bg-white px-3 py-2 text-xs shadow-lg"
          style={{
            left: Math.min(x(hover) + 10, width - 150),
            top: block.series.length > 1 ? 28 : 4,
          }}
        >
          <div className="mb-1 font-medium text-stone-900">{xs[hover]}</div>
          {block.series.map((s, si) => (
            <div key={s.name} className="flex items-center gap-2 text-stone-600">
              <span className="size-2 rounded-full" style={{ background: SERIES[si % SERIES.length] }} />
              {s.name}: <span className="font-medium tabular-nums text-stone-900">{s.points[hover]?.v ?? '—'}</span>
              {block.unit ? <span className="text-stone-400">{block.unit}</span> : null}
            </div>
          ))}
        </div>
      ) : null}
    </div>
  )
}
