import { useEffect, useState } from "react";
import { AppShell } from "../components/layout/AppShell";
import { DocumentIngestionWizardPage } from "../pages/DocumentIngestionWizardPage";
import { KnowledgeBasesPage } from "../pages/KnowledgeBasesPage";
import { OverviewPage } from "../pages/OverviewPage";
import { QueryPage } from "../pages/QueryPage";
import { SettingsPage } from "../pages/SettingsPage";
import { SidecarPocPage } from "../pages/SidecarPocPage";
import { WorkbenchProvider } from "./providers";
import { routes, type RouteId } from "./routes";

function routeFromHash(): RouteId {
  const hash = window.location.hash.replace(/^#\/?/, "");
  if (hash === "sidecar-poc") return "sidecar-poc";
  return routes.find((route) => route.path === hash || route.id === hash)?.id || "overview";
}

function renderRoute(routeId: RouteId) {
  switch (routeId) {
    case "knowledge-bases":
      return <KnowledgeBasesPage />;
    case "document-ingestion":
      return <DocumentIngestionWizardPage />;
    case "sidecar-poc":
      return <SidecarPocPage />;
    case "query":
      return <QueryPage />;
    case "settings":
      return <SettingsPage />;
    default:
      return <OverviewPage />;
  }
}

export function App() {
  const [routeId, setRouteId] = useState<RouteId>(routeFromHash);

  useEffect(() => {
    const onHashChange = () => setRouteId(routeFromHash());
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  return (
    <WorkbenchProvider>
      <AppShell activeRoute={routeId}>{renderRoute(routeId)}</AppShell>
    </WorkbenchProvider>
  );
}
