import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { parse, stringify } from 'yaml'
import { api, type Frame, type PanelSpec, type QuerySpec, type SourceCatalog, type Viz as VizKind } from '../api'
import { PanelCard, PanelGrid, Viz } from '../components/panels'
import { rowsToFrames } from '../frames'
import { Button, ErrorNote, Field, Icon, Loading, Modal, PageHeader, Spinner } from '../ui'
import { cx, inputCls } from '../lib'
import { useProjectId } from '../hooks'

export function DashboardPage() {
  const pid = useProjectId()
  const { slug = '' } = useParams()
  const [params, setParams] = useSearchParams()
  const vars = Object.fromEntries([...params.entries()].filter(([k]) => k !== 'edit'))
  const render = useQuery({ queryKey: ['dashboard', pid, slug, vars], queryFn: () => api.renderDashboard(pid, slug, vars), placeholderData: (prev) => prev })
  const [editing, setEditing] = useState<number | 'new' | null>(params.get('edit') === 'new' ? 'new' : null)
  if (render.isLoading) return <Loading />
  if (render.error) return <ErrorNote error={render.error} />
  const d = render.data!
  const values = Object.fromEntries(d.variables.map((v) => [v.name, v.value]))
  return (
    <div>
      <PageHeader
        title={d.dashboard.title}
        subtitle={d.dashboard.description}
        actions={
          <>
            {render.isFetching ? <Spinner /> : null}
            <Button icon="history" onClick={() => void render.refetch()}>
              Refresh
            </Button>
            <Link to={`/p/${pid}/workspace?path=${encodeURIComponent(d.dashboard.path)}`}>
              <Button icon="code">YAML</Button>
            </Link>
            <Button variant="primary" icon="plus" onClick={() => setEditing('new')}>
              Add panel
            </Button>
          </>
        }
      />
      {d.variables.length ? (
        <div className="mb-6 flex flex-wrap items-end gap-4">
          {d.variables.map((v) => (
            <label key={v.name} className="block">
              <span className="mb-1 block text-xs font-medium text-stone-500">{v.label}</span>
              {v.error ? (
                <span className="text-xs text-critical-ink">{v.error}</span>
              ) : (
                <select
                  className={cx(inputCls, 'min-w-48')}
                  value={String(v.value ?? '')}
                  onChange={(e) => {
                    const next = new URLSearchParams(params)
                    next.set(v.name, e.target.value)
                    next.delete('edit')
                    setParams(next)
                  }}
                >
                  {v.options.map((o) => (
                    <option key={String(o.value)} value={String(o.value)}>
                      {o.text}
                    </option>
                  ))}
                </select>
              )}
            </label>
          ))}
        </div>
      ) : null}
      {d.panels.length === 0 ? (
        <div className="rounded-xl border border-dashed border-stone-300 p-10 text-center text-sm text-stone-500">
          No panels yet.{' '}
          <button className="text-sky-700 hover:underline" onClick={() => setEditing('new')}>
            Add the first one
          </button>
        </div>
      ) : (
        <PanelGrid
          panels={d.panels}
          render={(p, i) => (
            <PanelCard
              panel={p}
              actions={
                <button className="hover:text-stone-900" title="Edit panel" aria-label="Edit panel" onClick={() => setEditing(i)}>
                  <Icon name="edit" className="size-3.5" />
                </button>
              }
            />
          )}
        />
      )}
      {editing !== null ? (
        <PanelEditor
          projectId={pid}
          path={d.dashboard.path}
          index={editing}
          initial={editing === 'new' ? { title: '', viz: 'table', width: 'half' } : d.dashboard.panels[editing]}
          variables={values}
          onClose={() => {
            setEditing(null)
            if (params.get('edit')) {
              const next = new URLSearchParams(params)
              next.delete('edit')
              setParams(next)
            }
          }}
        />
      ) : null}
    </div>
  )
}

type Mode = 'tool' | 'code' | 'ref' | 'data'

const VIZ: { key: VizKind; label: string }[] = [
  { key: 'table', label: 'Table' },
  { key: 'timeseries', label: 'Time series' },
  { key: 'bar', label: 'Bar' },
  { key: 'stat', label: 'Stat' },
  { key: 'status', label: 'Status' },
  { key: 'text', label: 'Text' },
]

function argsTemplate(catalog: SourceCatalog[] | undefined, source: string, tool: string): string {
  const t = catalog?.find((c) => c.name === source)?.tools.find((x) => x.name === tool)
  const props = t?.parameters.properties ?? {}
  const out: Record<string, unknown> = {}
  for (const [k, p] of Object.entries(props)) if ((t?.parameters.required ?? []).includes(k)) out[k] = p.default ?? (p.type === 'integer' || p.type === 'number' ? 0 : '')
  return JSON.stringify(out, null, 2)
}

/** Edit one panel: its query (a source tool, Python across sources, or a saved query), how it is shown, and preview it live. */
function PanelEditor({
  projectId,
  path,
  index,
  initial,
  variables,
  onClose,
}: {
  projectId: number
  path: string
  index: number | 'new'
  initial: PanelSpec
  variables: Record<string, unknown>
  onClose: () => void
}) {
  const qc = useQueryClient()
  const catalog = useQuery({ queryKey: ['catalog', projectId], queryFn: () => api.catalog(projectId) })
  const q = initial.query ?? {}
  const [title, setTitle] = useState(initial.title ?? '')
  const [description, setDescription] = useState(initial.description ?? '')
  const [viz, setViz] = useState<VizKind>(initial.viz)
  const [width, setWidth] = useState(initial.width ?? 'half')
  const [mode, setMode] = useState<Mode>(q.code ? 'code' : q.ref ? 'ref' : initial.data !== undefined && !initial.query ? 'data' : 'tool')
  const [source, setSource] = useState(q.source ?? '')
  const [tool, setTool] = useState(q.tool ?? '')
  const [args, setArgs] = useState(JSON.stringify(q.args ?? {}, null, 2))
  const [code, setCode] = useState(q.code ?? '')
  const [ref, setRef] = useState(q.ref ?? '')
  const [data, setData] = useState(initial.data !== undefined ? JSON.stringify(initial.data, null, 2) : '[]')
  const [options, setOptions] = useState(stringify(initial.options ?? {}).trim() === '{}' ? '' : stringify(initial.options ?? {}))
  const [error, setError] = useState<string | null>(null)
  const [preview, setPreview] = useState<{ frames: Frame[]; error: string | null; spec: PanelSpec } | null>(null)

  function build(): PanelSpec {
    const spec: PanelSpec = { title, viz, width }
    if (description) spec.description = description
    const opts = options.trim() ? (parse(options) as PanelSpec['options']) : undefined
    if (opts && Object.keys(opts).length) spec.options = opts
    if (viz === 'text') return spec
    let query: QuerySpec | undefined
    if (mode === 'tool') {
      const parsed = args.trim() ? (JSON.parse(args) as Record<string, unknown>) : {}
      query = { source, tool, ...(Object.keys(parsed).length ? { args: parsed } : {}) }
    } else if (mode === 'code') query = { code }
    else if (mode === 'ref') query = { ref }
    else spec.data = JSON.parse(data) as unknown
    if (query) spec.query = query
    return spec
  }

  const run = useMutation({
    mutationFn: async () => {
      const spec = build()
      if (!spec.query) return { frames: rowsToFrames(spec.data), error: null, spec }
      const r = await api.query(projectId, spec.query, variables)
      return { ...r, spec }
    },
    onMutate: () => setError(null),
    onSuccess: setPreview,
    onError: (e) => setError((e as Error).message),
  })

  const save = useMutation({
    mutationFn: async (remove: boolean) => {
      const file = await api.file(projectId, path)
      const doc = (parse(file.content) ?? {}) as { panels?: PanelSpec[] }
      const panels = [...(doc.panels ?? [])]
      if (remove && index !== 'new') panels.splice(index, 1)
      else if (index === 'new') panels.push(build())
      else panels[index] = build()
      return api.saveFile(projectId, path, stringify({ ...doc, panels }), remove ? `Removed panel ${title}` : `Edited panel ${title}`)
    },
    onSuccess: () => {
      void qc.invalidateQueries()
      onClose()
    },
    onError: (e) => setError((e as Error).message),
  })

  const tools = catalog.data?.find((c) => c.name === source)?.tools ?? []
  const toolDoc = tools.find((t) => t.name === tool)
  return (
    <Modal open onClose={onClose} title={index === 'new' ? 'Add panel' : `Edit panel`}>
      <div className="-mx-2 max-h-[75vh] space-y-4 overflow-y-auto px-2">
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Title">
            <input className={inputCls} value={title} onChange={(e) => setTitle(e.target.value)} />
          </Field>
          <Field label="Visualization">
            <select className={inputCls} value={viz} onChange={(e) => setViz(e.target.value as VizKind)}>
              {VIZ.map((v) => (
                <option key={v.key} value={v.key}>
                  {v.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Width">
            <select className={inputCls} value={width} onChange={(e) => setWidth(e.target.value as 'full' | 'half' | 'third')}>
              <option value="full">Full</option>
              <option value="half">Half</option>
              <option value="third">Third</option>
            </select>
          </Field>
        </div>
        <Field label="Description">
          <input className={inputCls} value={description} onChange={(e) => setDescription(e.target.value)} />
        </Field>

        {viz !== 'text' ? (
          <div className="rounded-lg border border-stone-200 p-3">
            <div className="mb-3 flex gap-1">
              {(
                [
                  ['tool', 'Source tool'],
                  ['code', 'Python'],
                  ['ref', 'Saved query'],
                  ['data', 'Inline data'],
                ] as const
              ).map(([m, label]) => (
                <button
                  key={m}
                  type="button"
                  onClick={() => setMode(m)}
                  className={cx('rounded-full px-3 py-1 text-xs font-medium', mode === m ? 'bg-stone-900 text-white' : 'bg-stone-100 text-stone-600 hover:bg-stone-200')}
                >
                  {label}
                </button>
              ))}
            </div>
            {mode === 'tool' ? (
              <div className="space-y-3">
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field label="Source">
                    <select
                      className={inputCls}
                      value={source}
                      onChange={(e) => {
                        setSource(e.target.value)
                        setTool('')
                      }}
                    >
                      <option value="">choose</option>
                      {catalog.data?.map((c) => (
                        <option key={c.name} value={c.name}>
                          {c.name}
                        </option>
                      ))}
                    </select>
                  </Field>
                  <Field label="Tool">
                    <select
                      className={inputCls}
                      value={tool}
                      onChange={(e) => {
                        setTool(e.target.value)
                        setArgs(argsTemplate(catalog.data, source, e.target.value))
                      }}
                    >
                      <option value="">choose</option>
                      {tools.map((t) => (
                        <option key={t.name} value={t.name}>
                          {t.name}
                        </option>
                      ))}
                    </select>
                  </Field>
                </div>
                {toolDoc ? (
                  <p className="text-xs text-stone-500">
                    {toolDoc.description}
                    {Object.keys(toolDoc.parameters.properties ?? {}).length ? (
                      <span className="block font-mono">params: {Object.keys(toolDoc.parameters.properties ?? {}).join(', ')}</span>
                    ) : null}
                  </p>
                ) : null}
                <Field label="Arguments (JSON)" hint={'Use "${variable}" for dashboard variables, e.g. "${customer}".'}>
                  <textarea className={cx(inputCls, 'font-mono text-xs')} rows={4} value={args} onChange={(e) => setArgs(e.target.value)} />
                </Field>
              </div>
            ) : null}
            {mode === 'code' ? (
              <Field label="Python" hint="Import a source as a module and await its tools; dashboard variables are defined as Python variables. The last expression is the result — a list of dicts becomes a table.">
                <textarea
                  className={cx(inputCls, 'font-mono text-xs')}
                  rows={10}
                  value={code}
                  spellCheck={false}
                  onChange={(e) => setCode(e.target.value)}
                  placeholder={'import crm\naccounts = await crm.list_accounts()\n[{"name": a["name"], "arr": a["arr"]} for a in accounts]'}
                />
              </Field>
            ) : null}
            {mode === 'ref' ? (
              <Field label="Saved query" hint="The file name in queries/, without .yaml.">
                <input className={cx(inputCls, 'font-mono')} value={ref} onChange={(e) => setRef(e.target.value)} />
              </Field>
            ) : null}
            {mode === 'data' ? (
              <Field label="Data (JSON)">
                <textarea className={cx(inputCls, 'font-mono text-xs')} rows={6} value={data} onChange={(e) => setData(e.target.value)} />
              </Field>
            ) : null}
          </div>
        ) : null}

        <Field
          label={viz === 'text' ? 'Content (YAML: content: | markdown)' : 'Options (YAML)'}
          hint={
            viz === 'text'
              ? undefined
              : 'unit, decimals, scale, fields: [..], series_by, highlight_from, reduce, thresholds: [{value, status: good|warning|serious|critical}], status_field, note_field'
          }
        >
          <textarea
            className={cx(inputCls, 'font-mono text-xs')}
            rows={4}
            value={options}
            onChange={(e) => setOptions(e.target.value)}
            placeholder={viz === 'text' ? 'content: |\n  ## Notes' : 'unit: "%"\nfields: [date, value]'}
          />
        </Field>

        <ErrorNote error={error} />
        {preview ? (
          <div>
            <div className="mb-1 text-xs font-semibold tracking-wider text-stone-500 uppercase">Preview</div>
            {preview.error ? <ErrorNote error={preview.error} /> : <PanelCard panel={{ spec: preview.spec, frames: preview.frames, error: null }} />}
          </div>
        ) : null}
        {viz === 'text' && options ? (
          <div className="rounded-lg border border-stone-200 p-3">
            <Viz spec={{ viz: 'text', options: (parse(options) ?? {}) as PanelSpec['options'] }} frames={[]} />
          </div>
        ) : null}
      </div>
      <div className="mt-4 flex items-center justify-between gap-2 border-t border-stone-100 pt-4">
        <div>
          {index !== 'new' ? (
            <Button variant="danger" icon="trash" loading={save.isPending && save.variables === true} onClick={() => confirm('Remove this panel?') && save.mutate(true)}>
              Remove
            </Button>
          ) : null}
        </div>
        <div className="flex gap-2">
          {viz !== 'text' ? (
            <Button icon="play" loading={run.isPending} onClick={() => run.mutate()}>
              Run query
            </Button>
          ) : null}
          <Button variant="primary" loading={save.isPending && save.variables === false} onClick={() => save.mutate(false)}>
            Save panel
          </Button>
        </div>
      </div>
    </Modal>
  )
}
