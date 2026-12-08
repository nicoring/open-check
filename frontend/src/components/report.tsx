import { useState } from 'react'
import type { Insight, RunDetail } from '../api'
import { Card, HealthBadge, Icon, SectionTitle } from '../ui'
import { BlockView } from './blocks'
import { InsightCard } from './insights'
import { relTime } from '../lib'

/** The briefing produced by one check run: headline → actions → supporting views → all clear. */
export function ReportView({ run, onAsk }: { run: RunDetail; onAsk?: (i: Insight) => void }) {
  const report = run.report
  const [showResolved, setShowResolved] = useState(false)
  if (!report) return null
  const open = run.insights.filter((i) => i.state !== 'resolved')
  const resolved = run.insights.filter((i) => i.state === 'resolved')
  const newCount = open.filter((i) => i.state === 'new').length

  return (
    <div className="space-y-8">
      <Card className="p-6">
        <div className="mb-3 flex flex-wrap items-center gap-2 text-xs text-stone-500">
          <HealthBadge health={report.health} size="lg" />
          <span>
            {run.flow_name} · {relTime(run.finished_at ?? run.created_at)} · {run.trigger === 'schedule' ? 'scheduled' : 'manual'} run
          </span>
        </div>
        <h2 className="text-xl font-semibold leading-snug tracking-tight text-balance text-stone-900 sm:text-2xl">{report.headline}</h2>
        {report.tldr.length ? (
          <ul className="mt-4 space-y-2">
            {report.tldr.map((t, i) => (
              <li key={i} className="flex items-start gap-2.5 text-[15px] text-stone-700">
                <span className="mt-2 size-1.5 shrink-0 rounded-full bg-stone-400" />
                <span>{t}</span>
              </li>
            ))}
          </ul>
        ) : null}
        <div className="mt-4 flex flex-wrap gap-x-4 gap-y-1 text-xs text-stone-500">
          <span>
            {open.length} item{open.length === 1 ? '' : 's'} to look at{newCount ? ` (${newCount} new)` : ''}
          </span>
          {resolved.length ? <span>{resolved.length} resolved since last run</span> : null}
          {report.all_clear.length ? <span>{report.all_clear.length} checks fine</span> : null}
        </div>
      </Card>

      {open.length ? (
        <section>
          <SectionTitle>What needs attention</SectionTitle>
          <div className="space-y-3">
            {open.map((i, idx) => (
              <InsightCard key={i.id} insight={i} onAsk={onAsk} defaultOpen={idx === 0} />
            ))}
          </div>
        </section>
      ) : null}

      {report.blocks.length ? (
        <section>
          <SectionTitle>Supporting views</SectionTitle>
          <div className="space-y-4">
            {report.blocks.map((b, i) => (
              <BlockView key={i} block={b} />
            ))}
          </div>
        </section>
      ) : null}

      {resolved.length || report.all_clear.length ? (
        <section className="grid gap-4 md:grid-cols-2">
          {report.all_clear.length ? (
            <Card className="p-5">
              <SectionTitle>Checked and fine</SectionTitle>
              <ul className="space-y-1.5">
                {report.all_clear.map((c, i) => (
                  <li key={i} className="flex items-start gap-2 text-sm text-stone-600">
                    <Icon name="check" className="mt-0.5 size-4 shrink-0 text-good" />
                    {c}
                  </li>
                ))}
              </ul>
            </Card>
          ) : null}
          {resolved.length ? (
            <Card className="p-5">
              <SectionTitle
                action={
                  <button className="text-xs text-stone-500 hover:underline" onClick={() => setShowResolved((v) => !v)}>
                    {showResolved ? 'Hide' : 'Show'}
                  </button>
                }
              >
                Resolved since last run
              </SectionTitle>
              {showResolved ? (
                <div className="space-y-2">
                  {resolved.map((i) => (
                    <InsightCard key={i.id} insight={i} />
                  ))}
                </div>
              ) : (
                <ul className="space-y-1.5">
                  {resolved.map((i) => (
                    <li key={i.id} className="text-sm text-stone-600 line-through decoration-stone-300">
                      {i.title}
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          ) : null}
        </section>
      ) : null}
    </div>
  )
}
