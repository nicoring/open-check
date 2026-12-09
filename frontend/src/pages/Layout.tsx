import { useQuery } from '@tanstack/react-query'
import { Suspense } from 'react'
import { Link, NavLink, Outlet } from 'react-router-dom'
import { api } from '../api'
import { useProjectId, useSystem } from '../hooks'
import { ErrorNote, Icon, type IconName, Loading } from '../ui'
import { cx } from '../lib'

export function DemoBanner() {
  const sys = useSystem()
  if (!sys.data?.demo_mode) return null
  return (
    <div className="border-b border-amber-200 bg-amber-50 px-6 py-2 text-xs text-warning-ink">
      <span className="font-semibold">Offline demo model.</span> Runs use a deterministic stand-in that only understands the
      demo sources. Set <code className="font-mono">ANTHROPIC_API_KEY</code> (or{' '}
      <code className="font-mono">OPEN_CHECKER_DEFAULT_MODEL</code>) and restart for real AI analysis.
    </div>
  )
}

export function ProjectLayout() {
  const pid = useProjectId()
  const projects = useQuery({ queryKey: ['projects'], queryFn: api.projects })
  const proposals = useQuery({ queryKey: ['proposals', pid, 'pending'], queryFn: () => api.proposals(pid), refetchInterval: 15_000 })
  const actions = useQuery({ queryKey: ['actions', pid], queryFn: () => api.actions(pid), refetchInterval: 15_000 })
  const project = projects.data?.find((p) => p.id === pid)
  const reviews = (proposals.data?.length ?? 0) + (actions.data?.filter((a) => a.status === 'pending').length ?? 0)

  const nav: { to: string; label: string; icon: IconName; end?: boolean; badge?: number }[] = [
    { to: `/p/${pid}`, label: 'Home', icon: 'home', end: true },
    { to: `/p/${pid}/agents`, label: 'Agents', icon: 'bot' },
    { to: `/p/${pid}/dashboards`, label: 'Dashboards', icon: 'grid' },
    { to: `/p/${pid}/ask`, label: 'Ask', icon: 'chat' },
    { to: `/p/${pid}/review`, label: 'Review', icon: 'inbox', badge: reviews },
    { to: `/p/${pid}/workspace`, label: 'Workspace', icon: 'book' },
    { to: `/p/${pid}/evals`, label: 'Tests', icon: 'beaker' },
    { to: `/p/${pid}/activity`, label: 'Activity', icon: 'pulse' },
    { to: `/p/${pid}/sources`, label: 'Sources', icon: 'plug' },
  ]

  return (
    <div className="flex h-full">
      <aside className="hidden w-60 shrink-0 flex-col border-r border-stone-200 bg-white md:flex">
        <Link to="/" className="flex items-center gap-2 px-5 py-4">
          <img src="/favicon.svg" alt="" className="size-6" />
          <span className="font-semibold tracking-tight">open-checker</span>
        </Link>
        <div className="px-3">
          <Link to="/" className="flex items-center justify-between rounded-lg border border-stone-200 px-3 py-2 text-sm hover:bg-stone-50" title="Switch project">
            <span className="flex min-w-0 items-center gap-2">
              <span className="truncate font-medium">{project?.name ?? '…'}</span>
            </span>
            <Icon name="chevron" className="size-3.5 rotate-90 text-stone-400" />
          </Link>
        </div>
        <nav className="mt-4 flex-1 space-y-0.5 px-3">
          {nav.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              end={n.end}
              className={({ isActive }) =>
                cx(
                  'flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium',
                  isActive ? 'bg-stone-100 text-stone-900' : 'text-stone-600 hover:bg-stone-50 hover:text-stone-900',
                )
              }
            >
              <Icon name={n.icon} className="size-4" />
              <span className="flex-1">{n.label}</span>
              {n.badge ? (
                <span className="rounded-full bg-sky-600 px-1.5 py-0.5 text-[10px] font-semibold text-white" title={`${n.badge} waiting for you`}>
                  {n.badge}
                </span>
              ) : null}
            </NavLink>
          ))}
        </nav>
        <div className="border-t border-stone-200 px-3 py-3">
          <NavLink
            to={`/p/${pid}/settings`}
            className={({ isActive }) =>
              cx('flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm', isActive ? 'bg-stone-100 text-stone-900' : 'text-stone-500 hover:bg-stone-50')
            }
          >
            <Icon name="edit" className="size-4" /> Project settings
          </NavLink>
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        {/* compact nav for small screens */}
        <div className="flex gap-1 overflow-x-auto border-b border-stone-200 bg-white px-3 py-2 md:hidden">
          <Link to="/" className="px-2 py-1 text-sm font-semibold">
            ←
          </Link>
          {nav.map((n) => (
            <NavLink key={n.to} to={n.to} end={n.end} className={({ isActive }) => cx('rounded px-2 py-1 text-sm', isActive && 'bg-stone-100 font-medium')}>
              {n.label}
            </NavLink>
          ))}
        </div>
        <DemoBanner />
        <main className="min-h-0 flex-1 overflow-y-auto">
          <div className="mx-auto max-w-7xl px-6 py-8">
            {projects.isLoading ? <Loading /> : projects.error ? <ErrorNote error={projects.error} /> : (
              <Suspense fallback={<Loading />}>
                <Outlet />
              </Suspense>
            )}
          </div>
        </main>
      </div>
    </div>
  )
}
