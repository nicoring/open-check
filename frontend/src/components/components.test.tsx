import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import type { ActionRequest, Finding, Frame, ResolvedPanel } from '../api'
import { rowsToFrames, statusLevel, thresholdStatus, toSeries, toStats, toStatusItems } from '../frames'
import { duration, findingRank, relTime, splitDocument, stepSummary } from '../lib'
import { ActionCard } from './actions'
import { DocumentView } from './document'
import { FindingCard } from './findings'
import { PanelCard } from './panels'
import { Diff } from './proposals'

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

const usage: Frame = {
  name: 'result',
  fields: [
    { name: 'date', type: 'time', values: ['2026-12-08', '2026-12-06', '2026-12-07'] },
    { name: 'active_users', type: 'number', values: [180, 290, 200] },
    { name: 'note', type: 'string', values: ['a', 'b', 'c'] },
  ],
}

const errors: Frame = {
  name: 'result',
  fields: [
    { name: 'date', type: 'time', values: ['2026-12-01', '2026-12-01', '2026-12-02', '2026-12-02'] },
    { name: 'service', type: 'string', values: ['api', 'sync', 'api', 'sync'] },
    { name: 'error_rate', type: 'number', values: [0.01, 0.02, 0.015, 0.09] },
    { name: 'latency', type: 'number', values: [100, 200, 110, 400] },
  ],
}

function finding(over: Partial<Finding> & { key: string }): Finding {
  return {
    id: Math.floor(Math.random() * 1e6),
    run_id: 1,
    agent: 'daily',
    position: 0,
    state: 'new',
    title: over.key,
    labels: ['medium'],
    entity: null,
    first_seen_at: '2026-12-01T00:00:00Z',
    created_at: '2026-12-01T00:00:00Z',
    feedback: null,
    feedback_note: null,
    data: { summary: `summary of ${over.key}`, evidence: [{ source: 'crm', detail: 'renews in 24 days' }], action: 'Call them', confidence: 0.8 },
    ...over,
  }
}

describe('frames', () => {
  it('builds time series sorted by time, one per numeric field', () => {
    const s = toSeries([usage], { fields: ['date', 'active_users'] })
    expect(s.x).toEqual(['2026-12-06', '2026-12-07', '2026-12-08'])
    expect(s.series).toEqual([{ name: 'active_users', values: [290, 200, 180] }])
  })

  it('pivots on series_by and applies scale', () => {
    const s = toSeries([errors], { series_by: 'service', fields: ['date', 'error_rate'], scale: 100 })
    expect(s.series.map((x) => x.name)).toEqual(['api', 'sync'])
    expect(s.series[1].values[1]).toBeCloseTo(9)
  })

  it('takes the x axis from the chosen fields, categories for bars', () => {
    const accounts = rowsToFrames([
      { name: 'Alpha', arr: 312, renewal_date: '2027-01-02' },
      { name: 'Beta', arr: 42, renewal_date: '2027-04-18' },
    ])
    expect(toSeries(accounts, { fields: ['name', 'arr'] }).x).toEqual(['Alpha', 'Beta'])
    expect(toSeries(accounts, {}, 'category').x).toEqual(['Alpha', 'Beta'])
    expect(toSeries(accounts, {}).x).toEqual(['2027-01-02', '2027-04-18'])
  })

  it('reduces stats and reads string values', () => {
    const stats = toStats(rowsToFrames({ customers: 6, 'total ARR': 1200, plan: 'pro' }), {})
    expect(stats).toEqual([
      { label: 'customers', value: 6 },
      { label: 'total ARR', value: 1200 },
      { label: 'plan', value: 'pro' },
    ])
    expect(toStats([usage], { fields: ['active_users'], reduce: 'max' })[0].value).toBe(290)
  })

  it('maps status words and thresholds', () => {
    expect(statusLevel('Healthy')).toBe('good')
    expect(statusLevel('at risk')).toBe('watch')
    expect(statusLevel('down')).toBe('critical')
    expect(statusLevel('whatever')).toBe('unknown')
    const items = toStatusItems(rowsToFrames([{ name: 'Alpha', status: 'critical', note: 'errors' }]), {})
    expect(items[0]).toMatchObject({ name: 'Alpha', level: 'critical', note: 'errors' })
    const t = { thresholds: [{ value: 0, status: 'good' as const }, { value: 5, status: 'critical' as const }] }
    expect(thresholdStatus(3, t)).toBe('good')
    expect(thresholdStatus(7, t)).toBe('critical')
  })
})

describe('panels', () => {
  it('renders a time series with highlight and a data view', () => {
    const panel: ResolvedPanel = {
      spec: { title: 'Active users', viz: 'timeseries', options: { fields: ['date', 'active_users'], highlight_from: '2026-12-07' } },
      frames: [usage],
      error: null,
    }
    const { container } = render(<PanelCard panel={panel} />)
    expect(container.querySelector('svg[aria-label="Active users"] path')).not.toBeNull()
    expect(screen.getByText('changed')).toBeInTheDocument()
    fireEvent.click(screen.getByText('Data'))
    expect(screen.getByText('180')).toBeInTheDocument()
  })

  it('sorts status tiles worst first, with text labels', () => {
    const panel: ResolvedPanel = {
      spec: { title: 'Health', viz: 'status' },
      frames: rowsToFrames([
        { name: 'Alpha', status: 'good' },
        { name: 'Beta', status: 'critical', note: 'errors' },
      ]),
      error: null,
    }
    render(<PanelCard panel={panel} />)
    expect(screen.getAllByText(/^(Alpha|Beta)$/).map((e) => e.textContent)).toEqual(['Beta', 'Alpha'])
    expect(screen.getByText('Critical')).toBeInTheDocument()
    expect(screen.getByText('Good')).toBeInTheDocument()
  })

  it('shows query errors instead of a chart', () => {
    render(<PanelCard panel={{ spec: { title: 'Broken', viz: 'table', query: { source: 'crm', tool: 'nope' } }, frames: [], error: 'unknown tool crm.nope' }} />)
    expect(screen.getByRole('alert')).toHaveTextContent('unknown tool crm.nope')
  })
})

describe('documents', () => {
  const doc = '# Headline\n\nIntro.\n\n```panel\ntitle: A\nviz: table\ndata: [{x: 1}]\n```\n\nBetween.\n\n```panel\ntitle: B\nviz: text\n```\n'

  it('splits markdown and panel blocks in order', () => {
    const parts = splitDocument(doc)
    expect(parts.map((p) => p.kind)).toEqual(['md', 'panel', 'md', 'panel'])
    expect(parts[3]).toEqual({ kind: 'panel', index: 1 })
  })

  it('renders resolved panels in place', () => {
    const panels: ResolvedPanel[] = [
      { spec: { title: 'Table A', viz: 'table' }, frames: rowsToFrames([{ x: 42 }]), error: null },
      { spec: { title: 'Notes', viz: 'text', options: { content: 'Some **notes**' } }, frames: [], error: null },
    ]
    render(<DocumentView document={doc} panels={panels} />)
    expect(screen.getByRole('heading', { name: 'Headline' })).toBeInTheDocument()
    expect(screen.getByText('Table A')).toBeInTheDocument()
    expect(screen.getByText('42')).toBeInTheDocument()
    expect(screen.getByText('notes')).toBeInTheDocument()
  })
})

describe('findings', () => {
  it('ranks by severity label and puts resolved last', () => {
    const fs = [finding({ key: 'a', labels: ['low'] }), finding({ key: 'b', labels: ['critical'], state: 'resolved' }), finding({ key: 'c', labels: ['high', 'risk'] })]
    expect([...fs].sort((x, y) => findingRank(x) - findingRank(y)).map((f) => f.key)).toEqual(['c', 'a', 'b'])
  })

  it('asks for a reason when marked not useful', () => {
    wrap(<FindingCard finding={finding({ key: 'everfield:gap', labels: ['medium', 'data-quality'] })} projectId={1} defaultOpen />)
    expect(screen.getByText('renews in 24 days')).toBeInTheDocument()
    expect(screen.getByText('data-quality')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'No' }))
    expect(screen.getByPlaceholderText(/why not\?/i)).toBeInTheDocument()
    expect(screen.getByText(/proposes a rule or fact/i)).toBeInTheDocument()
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

describe('ActionCard', () => {
  const base: ActionRequest = {
    id: 7,
    run_id: 3,
    agent: 'customer-success',
    source: 'crm',
    tool: 'log_task',
    args: { account_id: 'copperleaf' },
    reason: 'Critical renewal risk',
    tool_call_id: 'call_1',
    status: 'pending',
    note: '',
    result: null,
    created_at: new Date().toISOString(),
    resolved_at: null,
  }

  it('explains that the run is paused and asks for a decision with a note', () => {
    wrap(<ActionCard action={base} />)
    expect(screen.getByText('crm.log_task')).toBeTruthy()
    expect(screen.getByText(/run is paused on this call/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Approve' })).toBeTruthy()
    expect(screen.getByPlaceholderText(/Optional note for the agent/)).toBeTruthy()
  })

  it('runs conversation requests right away and shows decided ones with the note', () => {
    wrap(<ActionCard action={{ ...base, tool_call_id: null }} />)
    expect(screen.getByRole('button', { name: 'Approve & run' })).toBeTruthy()
    wrap(<ActionCard action={{ ...base, id: 8, status: 'rejected', note: 'Jonas already called' }} />)
    expect(screen.getByText('rejected')).toBeTruthy()
    expect(screen.getByText('Jonas already called')).toBeTruthy()
  })
})
