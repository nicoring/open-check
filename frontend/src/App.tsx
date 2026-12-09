import { type ComponentType, lazy, Suspense } from 'react'
import { Route, Routes } from 'react-router-dom'
import { ProjectLayout } from './pages/Layout'
import { EmptyState, Loading } from './ui'

const page = <K extends string>(load: () => Promise<Record<K, ComponentType>>, name: K) => lazy(() => load().then((m) => ({ default: m[name] })))

const ActivityPage = page(() => import('./pages/Runs'), 'ActivityPage')
const AgentPage = page(() => import('./pages/Agent'), 'AgentPage')
const AgentsPage = page(() => import('./pages/Agents'), 'AgentsPage')
const AskPage = page(() => import('./pages/Ask'), 'AskPage')
const BuildPage = page(() => import('./pages/Build'), 'BuildPage')
const ModelsPage = page(() => import('./pages/Models'), 'ModelsPage')
const DashboardPage = page(() => import('./pages/Dashboard'), 'DashboardPage')
const DashboardsPage = page(() => import('./pages/Dashboards'), 'DashboardsPage')
const EvalsPage = page(() => import('./pages/Evals'), 'EvalsPage')
const HomePage = page(() => import('./pages/Home'), 'HomePage')
const KnowledgePage = page(() => import('./pages/Knowledge'), 'KnowledgePage')
const ProjectsPage = page(() => import('./pages/Projects'), 'ProjectsPage')
const ReviewPage = page(() => import('./pages/Review'), 'ReviewPage')
const RunPage = page(() => import('./pages/Run'), 'RunPage')
const SettingsPage = page(() => import('./pages/Settings'), 'SettingsPage')
const SourcesPage = page(() => import('./pages/Sources'), 'SourcesPage')

export default function App() {
  return (
    <Suspense fallback={<Loading />}>
      <Routes>
        <Route path="/" element={<ProjectsPage />} />
        <Route path="/p/:pid" element={<ProjectLayout />}>
          <Route index element={<HomePage />} />
          <Route path="agents" element={<AgentsPage />} />
          <Route path="build" element={<BuildPage />} />
          <Route path="build/:cid" element={<BuildPage />} />
          <Route path="models" element={<ModelsPage />} />
          <Route path="agents/:slug" element={<AgentPage />} />
          <Route path="dashboards" element={<DashboardsPage />} />
          <Route path="dashboards/:slug" element={<DashboardPage />} />
          <Route path="runs/:rid" element={<RunPage />} />
          <Route path="activity" element={<ActivityPage />} />
          <Route path="review" element={<ReviewPage />} />
          <Route path="workspace" element={<KnowledgePage />} />
          <Route path="evals" element={<EvalsPage />} />
          <Route path="sources" element={<SourcesPage />} />
          <Route path="ask" element={<AskPage />} />
          <Route path="ask/:cid" element={<AskPage />} />
          <Route path="settings" element={<SettingsPage />} />
        </Route>
        <Route
          path="*"
          element={
            <div className="p-10">
              <EmptyState icon="question" title="Page not found" />
            </div>
          }
        />
      </Routes>
    </Suspense>
  )
}
