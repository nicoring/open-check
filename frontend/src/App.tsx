import { lazy, Suspense } from 'react'
import { Route, Routes } from 'react-router-dom'
import { ProjectLayout } from './pages/Layout'
import { EmptyState, Loading } from './ui'

const AskPage = lazy(() => import('./pages/Ask').then((m) => ({ default: m.AskPage })))
const BriefingPage = lazy(() => import('./pages/Briefing').then((m) => ({ default: m.BriefingPage })))
const FlowPage = lazy(() => import('./pages/Flow').then((m) => ({ default: m.FlowPage })))
const FlowsPage = lazy(() => import('./pages/Flows').then((m) => ({ default: m.FlowsPage })))
const KnowledgePage = lazy(() => import('./pages/Knowledge').then((m) => ({ default: m.KnowledgePage })))
const ProjectsPage = lazy(() => import('./pages/Projects').then((m) => ({ default: m.ProjectsPage })))
const RunPage = lazy(() => import('./pages/Run').then((m) => ({ default: m.RunPage })))
const RunsPage = lazy(() => import('./pages/Runs').then((m) => ({ default: m.RunsPage })))
const SettingsPage = lazy(() => import('./pages/Settings').then((m) => ({ default: m.SettingsPage })))
const SourcesPage = lazy(() => import('./pages/Sources').then((m) => ({ default: m.SourcesPage })))

export default function App() {
  return (
    <Suspense fallback={<Loading />}>
      <Routes>
        <Route path="/" element={<ProjectsPage />} />
        <Route path="/p/:pid" element={<ProjectLayout />}>
          <Route index element={<BriefingPage />} />
          <Route path="flows" element={<FlowsPage />} />
          <Route path="flows/:fid" element={<FlowPage />} />
          <Route path="runs" element={<RunsPage />} />
          <Route path="runs/:rid" element={<RunPage />} />
          <Route path="knowledge" element={<KnowledgePage />} />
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
