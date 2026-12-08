import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, type Flow, type FlowInput } from '../api'
import { Button, ErrorNote, Field } from '../ui'
import { cx, inputCls } from '../lib'
import { useSystem } from '../hooks'

const SCHEDULES: { label: string; value: string }[] = [
  { label: 'Manual only', value: '' },
  { label: 'Weekdays 07:00 UTC', value: '0 7 * * 1-5' },
  { label: 'Every day 07:00 UTC', value: '0 7 * * *' },
  { label: 'Every hour', value: '0 * * * *' },
  { label: 'Mondays 08:00 UTC', value: '0 8 * * 1' },
]

const EMPTY: FlowInput = {
  name: '',
  description: '',
  instructions: '',
  audience: '',
  connector_ids: [],
  schedule: null,
  model: null,
  code_mode: true,
  enabled: true,
}

export function FlowForm({ projectId, flow, onSaved }: { projectId: number; flow?: Flow; onSaved: (f: Flow) => void }) {
  const qc = useQueryClient()
  const sys = useSystem()
  const connectors = useQuery({ queryKey: ['connectors', projectId], queryFn: () => api.connectors(projectId) })
  const [v, setV] = useState<FlowInput>(flow ? { ...EMPTY, ...flow } : EMPTY)
  const custom = !SCHEDULES.some((s) => s.value === (v.schedule ?? ''))
  const [customSchedule, setCustomSchedule] = useState(custom)
  const set = <K extends keyof FlowInput>(k: K, val: FlowInput[K]) => setV((p) => ({ ...p, [k]: val }))
  const m = useMutation({
    mutationFn: () => (flow ? api.updateFlow(flow.id, v) : api.createFlow(projectId, v)),
    onSuccess: (f) => {
      void qc.invalidateQueries()
      onSaved(f)
    },
  })
  const allSources = v.connector_ids.length === 0

  return (
    <form
      className="space-y-5"
      onSubmit={(e) => {
        e.preventDefault()
        m.mutate()
      }}
    >
      <Field label="Name">
        <input className={inputCls} value={v.name} onChange={(e) => set('name', e.target.value)} required placeholder="Daily customer health" />
      </Field>
      <Field label="What should the agent check?" hint="Write it like you would brief a new colleague: what to look at, what matters, what is noise.">
        <textarea
          className={inputCls}
          rows={6}
          value={v.instructions}
          onChange={(e) => set('instructions', e.target.value)}
          placeholder="Go through every customer and check usage, tickets and errors. Flag churn risks before renewals…"
        />
      </Field>
      <div className="grid gap-5 sm:grid-cols-2">
        <Field label="Who reads the briefing?" hint="Shapes tone and level of detail.">
          <input className={inputCls} value={v.audience} onChange={(e) => set('audience', e.target.value)} placeholder="VP Customer Success" />
        </Field>
        <Field label="Short description">
          <input className={inputCls} value={v.description} onChange={(e) => set('description', e.target.value)} />
        </Field>
      </div>
      <Field label="Sources">
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => set('connector_ids', [])}
            className={cx('rounded-full border px-3 py-1 text-sm', allSources ? 'border-stone-900 bg-stone-900 text-white' : 'border-stone-300 bg-white')}
          >
            All sources
          </button>
          {connectors.data?.map((c) => {
            const on = v.connector_ids.includes(c.id)
            return (
              <button
                key={c.id}
                type="button"
                onClick={() => set('connector_ids', on ? v.connector_ids.filter((i) => i !== c.id) : [...v.connector_ids, c.id])}
                className={cx('rounded-full border px-3 py-1 font-mono text-sm', on ? 'border-stone-900 bg-stone-900 text-white' : 'border-stone-300 bg-white')}
              >
                {c.name}
              </button>
            )
          })}
        </div>
      </Field>
      <div className="grid gap-5 sm:grid-cols-2">
        <Field label="Schedule" hint={customSchedule ? '5-field cron, UTC.' : undefined}>
          {customSchedule ? (
            <input className={cx(inputCls, 'font-mono')} value={v.schedule ?? ''} onChange={(e) => set('schedule', e.target.value || null)} placeholder="0 7 * * 1-5" />
          ) : (
            <select
              className={inputCls}
              value={v.schedule ?? ''}
              onChange={(e) => {
                if (e.target.value === '__custom') setCustomSchedule(true)
                else set('schedule', e.target.value || null)
              }}
            >
              {SCHEDULES.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
              <option value="__custom">Custom cron…</option>
            </select>
          )}
        </Field>
        <Field label="Model" hint={`Default: ${sys.data?.default_model ?? '…'}. Any pydantic-ai model id works.`}>
          <input className={cx(inputCls, 'font-mono')} list="models" value={v.model ?? ''} onChange={(e) => set('model', e.target.value || null)} placeholder="(project default)" />
          <datalist id="models">
            {sys.data?.model_suggestions.map((m) => (
              <option key={m} value={m} />
            ))}
          </datalist>
        </Field>
      </div>
      <div className="flex flex-wrap gap-6">
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={v.code_mode} onChange={(e) => set('code_mode', e.target.checked)} />
          Code mode <span className="text-stone-500">(agent writes sandboxed Python to query many sources at once)</span>
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={v.enabled} onChange={(e) => set('enabled', e.target.checked)} />
          Enabled
        </label>
      </div>
      <ErrorNote error={m.error} />
      <div className="flex justify-end">
        <Button type="submit" variant="primary" loading={m.isPending}>
          {flow ? 'Save changes' : 'Create flow'}
        </Button>
      </div>
    </form>
  )
}
