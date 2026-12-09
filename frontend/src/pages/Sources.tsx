import { useNavigate } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, type Connector, type ConnectorKind, type ConnectorTest, type ToolPolicy } from '../api'
import { Button, Card, EmptyState, ErrorNote, Field, Loading, Modal, PageHeader } from '../ui'
import { cx, inputCls } from '../lib'
import { useProjectId } from '../hooks'

const KIND_LABEL: Record<ConnectorKind, string> = { mcp: 'MCP server', http: 'REST API', demo: 'Demo data' }

const HTTP_TEMPLATE = JSON.stringify(
  [
    {
      name: 'get_account',
      method: 'GET',
      path: '/accounts/{account_id}',
      description: 'Fetch one account',
      params: { account_id: { type: 'string', required: true } },
    },
  ],
  null,
  2,
)

export function SourcesPage() {
  const pid = useProjectId()
  const nav = useNavigate()
  const connectors = useQuery({ queryKey: ['connectors', pid], queryFn: () => api.connectors(pid) })
  const [adding, setAdding] = useState(false)
  return (
    <div>
      <PageHeader
        title="Sources"
        subtitle="The systems agents can look at. Anything with an MCP server or a REST API works — agents see each source as a module of functions."
        actions={
          <>
            <Button icon="sparkle" onClick={() => nav(`/p/${pid}/build`)}>
              Set up with AI
            </Button>
            <Button variant="primary" icon="plus" onClick={() => setAdding(true)}>
              Add source
            </Button>
          </>
        }
      />
      {connectors.isLoading ? (
        <Loading />
      ) : connectors.error ? (
        <ErrorNote error={connectors.error} />
      ) : connectors.data?.length === 0 ? (
        <EmptyState icon="plug" title="No sources connected" action={<Button variant="primary" onClick={() => setAdding(true)}>Connect a source</Button>}>
          Connect your data warehouse, product analytics, support desk or observability tool through its MCP server or REST API.
        </EmptyState>
      ) : (
        <div className="space-y-3">
          {connectors.data?.map((c) => (
            <ConnectorRow key={c.id} c={c} />
          ))}
        </div>
      )}
      <Modal open={adding} onClose={() => setAdding(false)} title="Add source">
        <AddConnector projectId={pid} onDone={() => setAdding(false)} />
      </Modal>
    </div>
  )
}

function ConnectorRow({ c }: { c: Connector }) {
  const qc = useQueryClient()
  const [result, setResult] = useState<ConnectorTest | null>(null)
  const [editing, setEditing] = useState(false)
  const [perms, setPerms] = useState(false)
  const test = useMutation({ mutationFn: () => api.testConnector(c.id), onSuccess: setResult })
  const toggle = useMutation({ mutationFn: () => api.updateConnector(c.id, { enabled: !c.enabled }), onSuccess: () => void qc.invalidateQueries() })
  const del = useMutation({ mutationFn: () => api.deleteConnector(c.id), onSuccess: () => void qc.invalidateQueries() })
  return (
    <Card className="p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2">
            <span className="font-mono font-semibold">{c.name}</span>
            <span className="rounded bg-stone-100 px-1.5 py-0.5 text-xs text-stone-600">{KIND_LABEL[c.kind]}</span>
            {!c.enabled ? <span className="rounded bg-amber-50 px-1.5 py-0.5 text-xs text-warning-ink">disabled</span> : null}
          </div>
          <p className="mt-0.5 text-sm text-stone-600">{c.description || 'No description — add one so agents know what this source is for.'}</p>
          {Object.keys(c.tool_policy).length ? (
            <p className="mt-1 text-xs text-stone-500">
              {Object.entries(c.tool_policy)
                .filter(([, v]) => v !== 'allow')
                .map(([t, v]) => `${t}: ${v === 'ask' ? 'needs approval' : 'blocked'}`)
                .join(' · ')}
            </p>
          ) : null}
        </div>
        <div className="flex gap-1">
          <Button size="sm" icon="play" loading={test.isPending} onClick={() => test.mutate()}>
            Test
          </Button>
          <Button size="sm" variant="ghost" icon="shield" onClick={() => setPerms((v) => !v)}>
            Permissions
          </Button>
          <Button size="sm" variant="ghost" icon="edit" onClick={() => setEditing(true)}>
            Edit
          </Button>
          <Button size="sm" variant="ghost" onClick={() => toggle.mutate()}>
            {c.enabled ? 'Disable' : 'Enable'}
          </Button>
          <Button size="sm" variant="ghost" icon="trash" aria-label="Delete" onClick={() => confirm(`Remove source ${c.name}?`) && del.mutate()} />
        </div>
      </div>
      {result ? (
        <div className="mt-3">
          {result.ok ? (
            <div className="rounded-lg bg-stone-50 p-3">
              <div className="mb-2 text-xs font-medium text-good-ink">Connected · {result.tools.length} tools available to agents</div>
              <ul className="grid gap-1 sm:grid-cols-2">
                {result.tools.map((t) => (
                  <li key={t.name} className="text-xs">
                    <span className="font-mono font-medium">
                      {c.name}.{t.name}
                    </span>{' '}
                    <span className="text-stone-500">{t.description}</span>
                  </li>
                ))}
              </ul>
            </div>
          ) : (
            <ErrorNote error={result.error} />
          )}
        </div>
      ) : null}
      {perms ? <ToolPolicyEditor c={c} /> : null}
      <Modal open={editing} onClose={() => setEditing(false)} title={`Edit ${c.name}`}>
        <EditConnector c={c} onDone={() => setEditing(false)} />
      </Modal>
    </Card>
  )
}

const POLICIES: { key: ToolPolicy; label: string; hint: string }[] = [
  { key: 'allow', label: 'Allow', hint: 'Agents call it freely' },
  { key: 'ask', label: 'Ask', hint: 'Each call waits for your approval in Review' },
  { key: 'block', label: 'Block', hint: 'Agents never see it' },
]

/** Per-tool permissions: read-only tools stay on allow; anything that changes the world should ask. */
function ToolPolicyEditor({ c }: { c: Connector }) {
  const qc = useQueryClient()
  const test = useQuery({ queryKey: ['connector-tools', c.id], queryFn: () => api.testConnector(c.id), staleTime: 60_000 })
  const m = useMutation({
    mutationFn: (policy: Record<string, ToolPolicy>) => api.updateConnector(c.id, { tool_policy: policy }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ['connectors'] }),
  })
  if (test.isLoading) return <div className="mt-3"><Loading label="Loading tools…" /></div>
  if (!test.data?.ok) return <div className="mt-3"><ErrorNote error={test.data?.error ?? test.error} /></div>
  return (
    <div className="mt-3 rounded-lg border border-stone-200">
      <div className="border-b border-stone-100 px-3 py-2 text-xs text-stone-500">
        {POLICIES.map((p) => `${p.label}: ${p.hint}`).join(' · ')}
      </div>
      <ul className="divide-y divide-stone-100">
        {test.data.tools.map((t) => {
          const current = c.tool_policy[t.name] ?? 'allow'
          return (
            <li key={t.name} className="flex items-center justify-between gap-3 px-3 py-2">
              <div className="min-w-0">
                <div className="font-mono text-sm">{t.name}</div>
                <div className="truncate text-xs text-stone-500">{t.description}</div>
              </div>
              <div className="flex shrink-0 overflow-hidden rounded-lg border border-stone-200" role="radiogroup" aria-label={`Permission for ${t.name}`}>
                {POLICIES.map((p) => (
                  <button
                    key={p.key}
                    role="radio"
                    aria-checked={current === p.key}
                    title={p.hint}
                    disabled={m.isPending}
                    onClick={() => {
                      const next = { ...c.tool_policy, [t.name]: p.key }
                      if (p.key === 'allow') delete next[t.name]
                      m.mutate(next)
                    }}
                    className={cx(
                      'px-2.5 py-1 text-xs font-medium',
                      current === p.key ? (p.key === 'block' ? 'bg-critical-ink text-white' : p.key === 'ask' ? 'bg-amber-500 text-stone-950' : 'bg-stone-900 text-white') : 'bg-white text-stone-600 hover:bg-stone-50',
                    )}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            </li>
          )
        })}
      </ul>
      <ErrorNote error={m.error} />
    </div>
  )
}

function EditConnector({ c, onDone }: { c: Connector; onDone: () => void }) {
  const qc = useQueryClient()
  const [description, setDescription] = useState(c.description)
  const [config, setConfig] = useState(JSON.stringify(c.config, null, 2))
  const [jsonError, setJsonError] = useState<string | null>(null)
  const m = useMutation({
    mutationFn: (cfg: Record<string, unknown>) => api.updateConnector(c.id, { description, config: cfg }),
    onSuccess: () => {
      void qc.invalidateQueries()
      onDone()
    },
  })
  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault()
        try {
          setJsonError(null)
          m.mutate(JSON.parse(config) as Record<string, unknown>)
        } catch (err) {
          setJsonError(`Config is not valid JSON: ${(err as Error).message}`)
        }
      }}
    >
      <Field label="Description" hint="Agents read this to decide when to use the source.">
        <input className={inputCls} value={description} onChange={(e) => setDescription(e.target.value)} />
      </Field>
      <Field label="Configuration (JSON)" hint="Use ${ENV_VAR} placeholders for secrets — they are resolved from the server environment.">
        <textarea className={cx(inputCls, 'font-mono text-xs')} rows={12} value={config} onChange={(e) => setConfig(e.target.value)} />
      </Field>
      <ErrorNote error={jsonError ?? m.error} />
      <div className="flex justify-end">
        <Button type="submit" variant="primary" loading={m.isPending}>
          Save
        </Button>
      </div>
    </form>
  )
}

function AddConnector({ projectId, onDone }: { projectId: number; onDone: () => void }) {
  const qc = useQueryClient()
  const [kind, setKind] = useState<ConnectorKind>('mcp')
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [transport, setTransport] = useState<'url' | 'command'>('url')
  const [url, setUrl] = useState('')
  const [headers, setHeaders] = useState('')
  const [command, setCommand] = useState('')
  const [baseUrl, setBaseUrl] = useState('')
  const [endpoints, setEndpoints] = useState(HTTP_TEMPLATE)
  const [demoSource, setDemoSource] = useState('crm')
  const [formError, setFormError] = useState<string | null>(null)

  const m = useMutation({
    mutationFn: (config: Record<string, unknown>) => api.createConnector(projectId, { name, kind, description, config, tool_policy: {}, enabled: true }),
    onSuccess: () => {
      void qc.invalidateQueries()
      onDone()
    },
  })

  function parseHeaders(): Record<string, string> {
    const out: Record<string, string> = {}
    for (const line of headers.split('\n')) {
      const i = line.indexOf(':')
      if (i > 0) out[line.slice(0, i).trim()] = line.slice(i + 1).trim()
    }
    return out
  }

  function submit() {
    setFormError(null)
    try {
      if (kind === 'demo') return m.mutate({ source: demoSource })
      if (kind === 'mcp') {
        if (transport === 'url') return m.mutate({ url, headers: parseHeaders() })
        const [cmd, ...args] = command.trim().split(/\s+/)
        return m.mutate({ command: cmd, args })
      }
      return m.mutate({ base_url: baseUrl, headers: parseHeaders(), endpoints: JSON.parse(endpoints) as unknown })
    } catch (err) {
      setFormError(`Endpoints are not valid JSON: ${(err as Error).message}`)
    }
  }

  return (
    <form
      className="space-y-4"
      onSubmit={(e) => {
        e.preventDefault()
        submit()
      }}
    >
      <div className="grid grid-cols-3 gap-2">
        {(['mcp', 'http', 'demo'] as const).map((k) => (
          <button
            type="button"
            key={k}
            onClick={() => setKind(k)}
            className={cx('rounded-lg border p-3 text-left text-sm', kind === k ? 'border-stone-900 ring-1 ring-stone-900' : 'border-stone-200 hover:bg-stone-50')}
          >
            <div className="font-medium">{KIND_LABEL[k]}</div>
            <div className="text-xs text-stone-500">
              {k === 'mcp' ? 'Remote URL or local command' : k === 'http' ? 'Declare a few endpoints' : 'Built-in sample systems'}
            </div>
          </button>
        ))}
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field label="Name" hint="How agents refer to it, e.g. warehouse">
          <input className={cx(inputCls, 'font-mono')} value={name} onChange={(e) => setName(e.target.value.toLowerCase().replace(/[^a-z0-9_]/g, '_'))} required placeholder="warehouse" />
        </Field>
        <Field label="Description">
          <input className={inputCls} value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Snowflake: usage and revenue tables" />
        </Field>
      </div>
      {kind === 'mcp' ? (
        <>
          <div className="flex gap-4 text-sm">
            <label className="flex items-center gap-1.5">
              <input type="radio" checked={transport === 'url'} onChange={() => setTransport('url')} /> Streamable HTTP URL
            </label>
            <label className="flex items-center gap-1.5">
              <input type="radio" checked={transport === 'command'} onChange={() => setTransport('command')} /> Local command (stdio)
            </label>
          </div>
          {transport === 'url' ? (
            <>
              <Field label="Server URL">
                <input className={cx(inputCls, 'font-mono')} value={url} onChange={(e) => setUrl(e.target.value)} required placeholder="https://mcp.example.com/mcp" />
              </Field>
              <Field label="Headers (one per line)" hint="e.g. Authorization: Bearer ${MY_TOKEN} — placeholders are resolved from the server environment.">
                <textarea className={cx(inputCls, 'font-mono text-xs')} rows={2} value={headers} onChange={(e) => setHeaders(e.target.value)} />
              </Field>
            </>
          ) : (
            <Field label="Command" hint="Runs on the server, e.g. npx -y @some/mcp-server">
              <input className={cx(inputCls, 'font-mono')} value={command} onChange={(e) => setCommand(e.target.value)} required />
            </Field>
          )}
        </>
      ) : null}
      {kind === 'http' ? (
        <>
          <Field label="Base URL">
            <input className={cx(inputCls, 'font-mono')} value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} required placeholder="https://api.example.com/v1" />
          </Field>
          <Field label="Headers (one per line)">
            <textarea className={cx(inputCls, 'font-mono text-xs')} rows={2} value={headers} onChange={(e) => setHeaders(e.target.value)} placeholder="Authorization: Bearer ${API_TOKEN}" />
          </Field>
          <Field label="Endpoints (JSON)" hint="Each endpoint becomes a function. {placeholders} in the path are filled from params.">
            <textarea className={cx(inputCls, 'font-mono text-xs')} rows={10} value={endpoints} onChange={(e) => setEndpoints(e.target.value)} />
          </Field>
        </>
      ) : null}
      {kind === 'demo' ? (
        <Field label="Demo system">
          <select className={inputCls} value={demoSource} onChange={(e) => setDemoSource(e.target.value)}>
            {['crm', 'warehouse', 'analytics', 'support', 'observability'].map((s) => (
              <option key={s}>{s}</option>
            ))}
          </select>
        </Field>
      ) : null}
      <ErrorNote error={formError ?? m.error} />
      <div className="flex justify-end">
        <Button type="submit" variant="primary" loading={m.isPending}>
          Add source
        </Button>
      </div>
    </form>
  )
}
