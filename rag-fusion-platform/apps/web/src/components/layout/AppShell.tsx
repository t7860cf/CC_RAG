import type { ReactNode } from "react";
import type { RouteId } from "../../app/routes";
import { ContextPanel } from "../status/ContextPanel";
import { SidebarNav } from "../navigation/SidebarNav";

export function AppShell({ activeRoute, children }: { activeRoute: RouteId; children: ReactNode }) {
  return (
    <div className={`app-shell route-${activeRoute}`}>
      <SidebarNav activeRoute={activeRoute} />
      <main className="workspace-main">{children}</main>
      {activeRoute === "overview" ? <ContextPanel /> : null}
    </div>
  );
}
