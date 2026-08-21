import type { QueryDebug } from "../../api/query";

export function QueryDebugPanel({ debug }: { debug?: QueryDebug | null }) {
  if (!debug) {
    return <p>暂无查询诊断。</p>;
  }

  const fields: Array<[string, keyof QueryDebug]> = [
    ["问题", "question"],
    ["模式", "mode"],
    ["Top K", "top_k"],
    ["有回答", "answer_present"],
    ["引用数", "citation_count"],
    ["含 snippet 引用", "citations_with_snippet"],
    ["raw_summary", "raw_summary"],
  ];

  return (
    <section className="query-debug">
      <h2>最近一次查询诊断</h2>
      <div className="debug-grid">
        {fields.map(([label, key]) => (
          <div key={key}>
            <span>{label}</span>
            <strong>{String(debug[key] ?? "-")}</strong>
          </div>
        ))}
      </div>
      {debug.warnings?.length ? <p>诊断提示：{debug.warnings.join("；")}</p> : null}
    </section>
  );
}
