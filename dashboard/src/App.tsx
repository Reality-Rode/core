import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { Shell } from "@/components/shell";
import { OverviewPage } from "@/pages/Overview";
import { AgentsPage } from "@/pages/Agents";
import { AgentDetailPage } from "@/pages/AgentDetail";
import { TracesPage } from "@/pages/Traces";
import { TraceInspectorPage } from "@/pages/TraceInspector";
import { KnowledgePage } from "@/pages/Knowledge";
import { EvalsPage } from "@/pages/Evals";
import { CorrelationPage } from "@/pages/Correlation";
import { SettingsPage } from "@/pages/Settings";
import { WorkflowPage } from "@/pages/Workflow";
import { ExperimentsPage } from "@/pages/Experiments";
import { StudioPage } from "@/pages/Studio";
import { EconomicsPage } from "@/pages/Economics";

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
