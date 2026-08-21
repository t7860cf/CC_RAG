export function OverviewPage() {
  return (
    <section className="page">
      <header className="page-header">
        <span>产品工作台</span>
        <h1>首页概览</h1>
        <p>按 RAG-Anything 解析、LightRAG 入库索引、RAG Fusion 产品管理的主线查看当前系统状态。</p>
      </header>
      <div className="flow-grid">
        <article>
          <strong>RAG-Anything 解析</strong>
          <p>将复杂文档转成 content_list 和 enhanced markdown，供后续验收和入库。</p>
        </article>
        <article>
          <strong>LightRAG 入库/索引/检索</strong>
          <p>承接产品 API 提交的文本和文件，执行知识图谱、向量索引和混合检索。</p>
        </article>
        <article>
          <strong>RAG Fusion 产品 API/WebUI 管理</strong>
          <p>统一管理知识库、文档详情、chunk 质量、引用证据和模型用量。</p>
        </article>
      </div>
    </section>
  );
}
