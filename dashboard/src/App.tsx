import { lazy } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { Shell } from "@/components/shell";

// Let the shared shell load the team picker while the selected page loads.
const OverviewPage = lazy(() => import("@/pages/Overview").then(m => ({ default: m.OverviewPage })));
const AgentsPage = lazy(() => import("@/pages/Agents").then(m => ({ default: m.AgentsPage })));
const AgentDetailPage = lazy(() => import("@/pages/AgentDetail").then(m => ({ default: m.AgentDetailPage })));
const TracesPage = lazy(() => import("@/pages/Traces").then(m => ({ default: m.TracesPage })));
const TraceInspectorPage = lazy(() => import("@/pages/TraceInspector").then(m => ({ default: m.TraceInspectorPage })));
const KnowledgePage = lazy(() => import("@/pages/Knowledge").then(m => ({ default: m.KnowledgePage })));
const EvalsPage = lazy(() => import("@/pages/Evals").then(m => ({ default: m.EvalsPage })));
const CorrelationPage = lazy(() => import("@/pages/Correlation").then(m => ({ default: m.CorrelationPage })));
const SettingsPage = lazy(() => import("@/pages/Settings").then(m => ({ default: m.SettingsPage })));
const WorkflowPage = lazy(() => import("@/pages/Workflow").then(m => ({ default: m.WorkflowPage })));
const ExperimentsPage = lazy(() => import("@/pages/Experiments").then(m => ({ default: m.ExperimentsPage })));
const ProjectsPage = lazy(() => import("@/pages/Projects").then(m => ({ default: m.ProjectsPage })));
const StudioPage = lazy(() => import("@/pages/Studio").then(m => ({ default: m.StudioPage })));
const EconomicsPage = lazy(() => import("@/pages/Economics").then(m => ({ default: m.EconomicsPage })));

export function App() {
  const match = window.location.pathname.match(/^\/o\/([^/]+)(?=\/|$)/);
  if (!match) {
    window.location.replace(`/o/default${window.location.pathname}${window.location.search}${window.location.hash}`);
    return null;
  }
  return (
    <BrowserRouter basename={`/o/${match[1]}`}>
      <Routes>
        <Route element={<Shell />}>
          <Route path="/" element={<OverviewPage />} />
          <Route path="/projects" element={<ProjectsPage />} />
          <Route path="/agents" element={<AgentsPage />} />
          <Route path="/agents/:id" element={<AgentDetailPage />} />
          <Route path="/traces" element={<TracesPage />} />
          <Route path="/traces/:id" element={<TraceInspectorPage />} />
          <Route path="/knowledge" element={<KnowledgePage />} />
          <Route path="/workflow" element={<WorkflowPage />} />
          <Route path="/experiments" element={<ExperimentsPage />} />
          <Route path="/economics" element={<EconomicsPage />} />
          <Route path="/studio" element={<StudioPage />} />
          <Route path="/evals" element={<EvalsPage />} />
          <Route path="/correlation" element={<CorrelationPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
