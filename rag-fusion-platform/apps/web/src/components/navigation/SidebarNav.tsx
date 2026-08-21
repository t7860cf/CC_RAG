import { routes, type RouteId } from "../../app/routes";

export function SidebarNav({ activeRoute }: { activeRoute: RouteId }) {
  return (
    <aside className="sidebar">
      <div className="brand">
        <strong>RAG Fusion 工作台</strong>
        <span>在当前页面选择知识库</span>
      </div>
      <nav aria-label="产品模块">
        {routes.map((route) => (
          <a key={route.id} className={route.id === activeRoute ? "active" : ""} href={`#/${route.path}`}>
            {route.label}
          </a>
        ))}
      </nav>
    </aside>
  );
}
