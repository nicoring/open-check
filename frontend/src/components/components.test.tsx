import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import type { Block, Insight, RunDetail } from '../api'
import { duration, relTime, stepSummary } from '../lib'
import { BlockView } from './blocks'
import { Diff } from './proposals'
import { ReportView } from './report'

class RO {
  observe() {}
  disconnect() {}
}
globalThis.ResizeObserver = RO as unknown as typeof ResizeObserver

function wrap(ui: ReactNode) {
  const qc = new QueryClient()
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  )
}

function insight(over: Partial<Insight> & { key: string; severity: Insight['severity'] }): Insight {
  return {
    id: Math.floor(Math.random() * 1e6),
    run_id: 1,
    flow_id: 1,
    state: 'new',
    title: over.key,
    entity: null,
    first_seen_at: '2026-12-01T00:00:00Z',
    created_at: '2026-12-01T00:00:00Z',
    feedback: null,
    feedback_note: null,
    data: {
      key: over.key,
      title: over.title ?? over.key,
      kind: 'risk',
      severity: over.severity,
      entity: null,
      summary: `summary of ${over.key}`,
      evidence: [{ source: 'crm', detail: 'renews in 24 days' }],
      recommended_action: 'Call them',
      confidence: 0.8,
    },
    ...over,
  }
}

const run: RunDetail = {
  id: 7,
  flow_id: 1,
  project_id: 1,
  kind: 'check',
  trigger: 'manual',
  status: 'succeeded',
  model: 'demo',
  created_at: '2026-12-08T07:00:00Z',
  started_at: '2026-12-08T07:00:00Z',
  finished_at: '2026-12-08T07:00:02Z',
  error: null,
  usage: {},
  headline: 'Copperleaf is at risk',
  health: 'critical',
  insight_count: 2,
  flow_name: 'Daily customer health',
  guidance: '',
  events: [],
  proposals: [],
  training: null,
  insights: [
    insight({ key: 'copperleaf:churn-risk', title: 'Copperleaf at risk', severity: 'critical' }),
    insight({ key: 'granite:expansion', title: 'Granite upsell', severity: 'medium', state: 'ongoing' }),
    insight({ key: 'everfield:tracking-gap', title: 'Tracking gap', severity: 'medium', state: 'resolved' }),
  ],
  report: {
    headline: 'Copperleaf is at risk ahead of renewal.',
    health: 'critical',
    tldr: ['Call Copperleaf today'],
    insights: [],
    blocks: [{ type: 'kpis', title: null, items: [{ label: 'ARR at risk', value: '$312k', delta: null, sentiment: 'bad' }] }],
    all_clear: ['Brightline: normal'],
    learnings: [],
  },
}

describe('ReportView', () => {
  it('leads with the headline and separates open from resolved insights', () => {
    wrap(<ReportView run={run} onAsk={() => {}} />)
    expect(screen.getByText('Copperleaf is at risk ahead of renewal.').tagName).toBe('H2')
    expect(screen.getByText('Needs action')).toBeInTheDocument()
    expect(screen.getByText('2 items to look at (1 new)')).toBeInTheDocument()
    expect(screen.getByText('Copperleaf at risk')).toBeInTheDocument()
    expect(screen.getByText('Brightline: normal')).toBeInTheDocument()
    expect(screen.getByText('Resolved since last run')).toBeInTheDocument()
    expect(screen.getByText('$312k')).toBeInTheDocument()
    // the first (most severe) insight is expanded with evidence and the drill-down action
    expect(screen.getByText('renews in 24 days')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /ask about this/i })).toBeInTheDocument()
  })

  it('asks for a reason when an insight is marked not useful', () => {
    wrap(<ReportView run={run} />)
    fireEvent.click(screen.getByRole('button', { name: 'No' }))
    expect(screen.getByPlaceholderText(/why\?/i)).toBeInTheDocument()
    expect(screen.getByText(/proposed to the knowledge base/i)).toBeInTheDocument()
  })
})

describe('blocks', () => {
  it('renders a time series with a table fallback', () => {
    const block: Block = {
      type: 'timeseries',
      title: 'Active users',
      unit: 'users',
      highlight_from: '2026-12-07',
      series: [
        {
          name: 'Active users',
          points: [
            { t: '2026-12-06', v: 290 },
            { t: '2026-12-07', v: 200 },
            { t: '2026-12-08', v: 180 },
          ],
        },
      ],
    }
    const { container } = render(<BlockView block={block} />)
    expect(container.querySelector('svg[aria-label="Active users"] path')).not.toBeNull()
    expect(screen.getByText('changed')).toBeInTheDocument()
    fireEvent.click(screen.getByText('Show data'))
    expect(screen.getByText('180')).toBeInTheDocument()
  })

  it('sorts the entity grid worst first, with text labels', () => {
    render(
      <BlockView
        block={{
          type: 'entities',
          title: 'Customer health',
          items: [
            { entity: 'Alpha', health: 'good', note: '' },
            { entity: 'Beta', health: 'critical', note: 'errors' },
          ],
        }}
      />,
    )
    const names = screen.getAllByText(/Alpha|Beta/).map((e) => e.textContent)
    expect(names).toEqual(['Beta', 'Alpha'])
    expect(screen.getByText('Needs action')).toBeInTheDocument()
    expect(screen.getByText('Healthy')).toBeInTheDocument()
  })
})

describe('Diff', () => {
  it('marks added lines', () => {
    const { container } = render(<Diff before={'# A\n'} after={'# A\n\n- new fact\n'} />)
    expect(container.textContent).toContain('+ - new fact')
  })
})

describe('lib', () => {
  it('formats durations and step summaries', () => {
    expect(duration('2026-01-01T00:00:00Z', '2026-01-01T00:00:02.500Z')).toBe('2.5 s')
    expect(duration(null, null)).toBe('—')
    expect(relTime(new Date().toISOString())).toBe('just now')
    expect(
      stepSummary([
        { type: 'tool', title: 'a', data: {}, duration_ms: 3, ok: true },
        { type: 'code', title: 'b', data: {}, duration_ms: 40, ok: true },
      ]),
    ).toBe('1 data call · 1 code run · 40 ms')
  })
})
