import { useWorkbench } from "../../app/providers";
import { CapabilityStatusPanel } from "./CapabilityStatusPanel";

export function ContextPanel() {
  const { apiBaseUrl, knowledgeBaseId } = useWorkbench();

  return (
    <aside className="context-panel">
      <CapabilityStatusPanel />
      <section className="context-section">
        <h2>当前上下文</h2>
        <dl>
          <div>
            <dt>API</dt>
            <dd>{apiBaseUrl}</dd>
          </div>
          <div>
            <dt>知识库</dt>
            <dd>{knowledgeBaseId}</dd>
          </div>
        </dl>
      </section>
    </aside>
  );
}
