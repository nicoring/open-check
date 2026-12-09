import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { api, type LLMConfig, type LLMKind, type LLMProvider } from '../api'
import { Button, Card, ErrorNote, Field, Icon, Loading, PageHeader, SectionTitle } from '../ui'
import { cx, inputCls } from '../lib'

/** Model providers, API keys and the default model. Instance-wide: shared by every project. */
export function ModelsPage() {
  const llm = useQuery({ queryKey: ['llm'], queryFn: api.llm })
  if (llm.isLoading) return <Loading />
  if (!llm.data) return <ErrorNote error={llm.error} />
  return (
    <div className="max-w-3xl space-y-8">
      <PageHeader
        title="Models & keys"
        subtitle="Which AI model the agents use. Keys are stored in this app's local database and never shown again. Each agent can pick its own model under Configure."
      />
      <DefaultModel cfg={llm.data} />
      <div>
        <SectionTitle>Providers</SectionTitle>
        <div className="space-y-3">
          {llm.data.providers.map((p) => (
            <ProviderCard key={p.id} provider={p} kind={llm.data.kinds.find((k) => k.kind === p.kind)} />
          ))}
          {llm.data.providers.length === 0 ? (
            <p className="text-sm text-stone-500">
              No provider yet: agents use the offline demo model, which only understands the demo data. Add one below.
            </p>
          ) : null}
        </div>
      </div>
      <AddProvider cfg={llm.data} />
    </div>
  )
}

function useSave() {
  const qc = useQueryClient()
  return (data: LLMConfig) => {
    qc.setQueryData(['llm'], data)
    void qc.invalidateQueries({ queryKey: ['system'] })
    void qc.invalidateQueries({ queryKey: ['agents'] })
    void qc.invalidateQueries({ queryKey: ['agent'] })
  }
}

function DefaultModel({ cfg }: { cfg: LLMConfig }) {
  const saved = useSave()
  const [model, setModel] = useState(cfg.default_model ?? '')
  const save = useMutation({ mutationFn: () => api.setDefaultModel(model.trim() || null), onSuccess: saved })
  const test = useMutation({ mutationFn: () => api.testModel(model.trim() || cfg.effective_model) })
  return (
    <Card className="p-5">
      <Field
        label="Default model"
        hint={
          <>
            Used by every agent that doesn't choose its own. Now: <code className="font-mono">{cfg.effective_model}</code>
            {cfg.demo_mode ? ' (offline demo)' : ''}. Small models (Haiku, gpt-5-mini) are cheapest for trying things out.
          </>
        }
      >
        <div className="flex gap-2">
          <select className={cx(inputCls, 'font-mono')} value={model} onChange={(e) => setModel(e.target.value)} aria-label="Default model">
            <option value="">Automatic (first provider, else demo)</option>
            {[...new Set([...cfg.suggestions, ...(cfg.default_model ? [cfg.default_model] : [])])].map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>
          <Button variant="primary" loading={save.isPending} disabled={(cfg.default_model ?? '') === model} onClick={() => save.mutate()}>
            Save
          </Button>
          <Button loading={test.isPending} onClick={() => test.mutate()} title="Send a one-word prompt to the model">
            Test
          </Button>
        </div>
      </Field>
      <ErrorNote error={save.error ?? test.error} />
      {test.data ? (
        <p className={cx('mt-2 text-sm', test.data.ok ? 'text-emerald-700' : 'text-red-700')}>
          {test.data.ok ? `Works (${test.data.ms} ms): “${test.data.message}”` : test.data.message}
        </p>
      ) : null}
    </Card>
  )
}

function ProviderCard({ provider, kind }: { provider: LLMProvider; kind?: LLMKind }) {
  const saved = useSave()
  const [key, setKey] = useState('')
  const [baseUrl, setBaseUrl] = useState(provider.base_url ?? '')
  const save = useMutation({
    mutationFn: () => api.saveProvider(provider.id, { kind: provider.kind, api_key: key || null, base_url: baseUrl || null }),
    onSuccess: (d) => {
      setKey('')
      saved(d)
    },
  })
  const del = useMutation({ mutationFn: () => api.deleteProvider(provider.id), onSuccess: saved })
  const models = useMutation({ mutationFn: () => api.providerModels(provider.id) })
  return (
    <Card className="p-5">
      <div className="flex items-start justify-between gap-3">
        <div>
          <div className="font-semibold">
            {provider.label} <span className="font-mono text-sm font-normal text-stone-500">{provider.id}:</span>
          </div>
          <div className="text-xs text-stone-500">
            {provider.has_key ? `Key ${provider.key_hint}` : 'No key'}
            {provider.base_url ? ` · ${provider.base_url}` : ''}
          </div>
        </div>
        <div className="flex gap-2">
          <Button size="sm" loading={models.isPending} onClick={() => models.mutate()}>
            List models
          </Button>
          <Button size="sm" variant="ghost" icon="trash" loading={del.isPending} onClick={() => confirm(`Remove ${provider.label}?`) && del.mutate()} aria-label="Remove" />
        </div>
      </div>
      <form
        className="mt-4 flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault()
          save.mutate()
        }}
      >
        <label className="min-w-56 flex-1 text-sm">
          <span className="mb-1 block text-xs text-stone-500">{provider.has_key ? 'Replace key' : 'API key'}</span>
          <input className={cx(inputCls, 'font-mono')} type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} placeholder={provider.has_key ? '••••••••' : 'paste key'} />
        </label>
        {kind?.needs_base_url || provider.base_url ? (
          <label className="min-w-56 flex-1 text-sm">
            <span className="mb-1 block text-xs text-stone-500">Base URL</span>
            <input className={cx(inputCls, 'font-mono')} value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} />
          </label>
        ) : null}
        <Button type="submit" loading={save.isPending} disabled={!key && baseUrl === (provider.base_url ?? '')}>
          Save
        </Button>
      </form>
      <ErrorNote error={save.error ?? del.error ?? models.error} />
      {models.data ? (
        <div className="mt-3 max-h-40 overflow-y-auto rounded-lg bg-stone-50 p-2 font-mono text-xs text-stone-600">
          {models.data.map((m) => (
            <div key={m}>
              {provider.id}:{m}
            </div>
          ))}
        </div>
      ) : null}
    </Card>
  )
}

function AddProvider({ cfg }: { cfg: LLMConfig }) {
  const saved = useSave()
  const [kind, setKind] = useState(cfg.kinds[0]?.kind ?? 'anthropic')
  const info = cfg.kinds.find((k) => k.kind === kind)
  const defaultId = kind === 'openai_compatible' ? 'local' : kind
  const [id, setId] = useState('')
  const [key, setKey] = useState('')
  const [baseUrl, setBaseUrl] = useState('')
  const add = useMutation({
    mutationFn: () => api.saveProvider(id.trim() || defaultId, { kind, api_key: key, base_url: baseUrl || null }),
    onSuccess: (d) => {
      setKey('')
      setId('')
      setBaseUrl('')
      saved(d)
    },
  })
  return (
    <Card className="p-5">
      <SectionTitle>Add a provider</SectionTitle>
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault()
          add.mutate()
        }}
      >
        <div className="flex flex-wrap gap-2">
          {cfg.kinds.map((k) => (
            <button
              type="button"
              key={k.kind}
              onClick={() => setKind(k.kind)}
              className={cx('rounded-lg border px-3 py-1.5 text-sm', kind === k.kind ? 'border-sky-600 bg-sky-50 text-sky-900' : 'border-stone-200 hover:bg-stone-50')}
            >
              {k.label}
            </button>
          ))}
        </div>
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Name" hint="Prefix of model ids">
            <input className={cx(inputCls, 'font-mono')} value={id} placeholder={defaultId} onChange={(e) => setId(e.target.value)} />
          </Field>
          <div className="sm:col-span-2">
            <Field
              label={info?.needs_key ? 'API key' : 'API key (optional)'}
              hint={
                info?.key_url ? (
                  <a className="underline" href={info.key_url} target="_blank" rel="noreferrer">
                    Get a key <Icon name="chevron" className="inline size-3" />
                  </a>
                ) : undefined
              }
            >
              <input className={cx(inputCls, 'font-mono')} type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} />
            </Field>
          </div>
        </div>
        {info?.needs_base_url ? (
          <Field label="Base URL" hint="e.g. http://localhost:11434/v1 for Ollama">
            <input className={cx(inputCls, 'font-mono')} value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} />
          </Field>
        ) : null}
        {info?.suggestions.length ? (
          <p className="text-xs text-stone-500">
            Models: {info.suggestions.map((m) => `${id.trim() || defaultId}:${m}`).join(', ')}. Without a default model chosen above, the first is used.
          </p>
        ) : null}
        <ErrorNote error={add.error} />
        <Button type="submit" variant="primary" icon="plus" loading={add.isPending}>
          Add provider
        </Button>
      </form>
    </Card>
  )
}
