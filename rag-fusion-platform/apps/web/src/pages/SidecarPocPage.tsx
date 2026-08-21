import { useMemo, useState } from "react";
import {
  runContentListSidecarPoc,
  type SidecarBlock,
  type SidecarPocResponse,
  type SidecarSemanticChunk,
} from "../api/sidecarPoc";

function countSummary(counts: Record<string, number>) {
  const entries = Object.entries(counts);
  if (!entries.length) return "暂无";
  return entries.map(([type, count]) => `${type}: ${count}`).join(" / ");
}

function pageLabel(positions?: Array<Record<string, unknown>>) {
  const anchors = new Set<string>();
  for (const position of positions || []) {
    const anchor = position.anchor;
    if (typeof anchor === "string" && anchor) anchors.add(anchor);
  }
  return anchors.size ? `页码 ${Array.from(anchors).join(", ")}` : "未返回页码";
}

function BlockCard({
  block,
  index,
  active,
  onSelect,
}: {
  block: SidecarBlock;
  index: number;
  active: boolean;
  onSelect: () => void;
}) {
  return (
    <button className={`sidecar-card ${active ? "active" : ""}`} type="button" onClick={onSelect}>
      <span>Block {index + 1}</span>
      <strong>{block.heading || "未命名段落"}</strong>
      <small>{pageLabel(block.positions)}</small>
      <p>{block.content}</p>
    </button>
  );
}

function ChunkCard({
  chunk,
  active,
  onSelect,
}: {
  chunk: SidecarSemanticChunk;
  active: boolean;
  onSelect: () => void;
}) {
  return (
    <button className={`sidecar-card ${active ? "active" : ""}`} type="button" onClick={onSelect}>
      <span>Chunk {chunk.chunk_index + 1}</span>
      <strong>{chunk.heading || "未命名 chunk"}</strong>
      <small>
        {chunk.char_count} 字 / {pageLabel(chunk.positions)}
      </small>
      <p>{chunk.content}</p>
    </button>
  );
}

export function SidecarPocPage() {
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [parser, setParser] = useState("mineru");
  const [parseMethod, setParseMethod] = useState("auto");
  const [result, setResult] = useState<SidecarPocResponse | null>(null);
  const [selectedBlockId, setSelectedBlockId] = useState("");
  const [selectedChunkId, setSelectedChunkId] = useState("");
  const [isRunning, setIsRunning] = useState(false);
  const [error, setError] = useState("");

  const selectedBlock = useMemo(() => {
    if (!result?.sidecar.blocks.length) return null;
    return result.sidecar.blocks.find((block) => block.blockid === selectedBlockId) || result.sidecar.blocks[0];
  }, [result, selectedBlockId]);

  const selectedChunk = useMemo(() => {
    if (!result?.semantic_chunks.length) return null;
    return result.semantic_chunks.find((chunk) => chunk.id === selectedChunkId) || result.semantic_chunks[0];
  }, [result, selectedChunkId]);

  async function runPoc() {
    if (!selectedFile) {
      setError("请先选择一个文件。");
      return;
    }
    try {
      setIsRunning(true);
      setError("");
      const response = await runContentListSidecarPoc(selectedFile, parser, parseMethod);
      setResult(response);
      setSelectedBlockId(response.sidecar.blocks[0]?.blockid || "");
      setSelectedChunkId(response.semantic_chunks[0]?.id || "");
    } catch (err) {
      setResult(null);
      setError(err instanceof Error ? err.message : "Sidecar POC 执行失败");
    } finally {
      setIsRunning(false);
    }
  }

  return (
    <section className="page">
      <header className="page-header">
        <span>上游链路验证</span>
        <h1>content_list 转 LightRAG sidecar POC</h1>
        <p>
          上传文件后先调用 RAG-Anything/MinerU 生成 content_list，再复用 LightRAG MinerU IR Builder 和
          write_sidecar 生成 sidecar。本页面只验证链路，不写入知识库。
        </p>
      </header>

      <div className="sidecar-poc-workbench">
        <aside className="sidecar-poc-controls">
          <section className="control-section">
            <h2>运行参数</h2>
            <label className="field">
              <span>选择文件</span>
              <input type="file" onChange={(event) => setSelectedFile(event.target.files?.[0] || null)} />
            </label>
            <label className="field">
              <span>解析器</span>
              <select value={parser} onChange={(event) => setParser(event.target.value)}>
                <option value="mineru">MinerU</option>
                <option value="docling">Docling</option>
              </select>
            </label>
            <label className="field">
              <span>解析方式</span>
              <select value={parseMethod} onChange={(event) => setParseMethod(event.target.value)}>
                <option value="auto">auto</option>
                <option value="ocr">ocr</option>
                <option value="txt">txt</option>
              </select>
            </label>
            <button className="primary-action" type="button" disabled={isRunning} onClick={runPoc}>
              {isRunning ? "正在运行 POC..." : "运行 sidecar POC"}
            </button>
            {error ? <p className="error-text">{error}</p> : null}
          </section>

          <section className="control-section">
            <h2>链路输出</h2>
            {result ? (
              <dl className="sidecar-poc-facts">
                <dt>文件</dt>
                <dd>{result.document_name}</dd>
                <dt>content_list</dt>
                <dd>
                  {result.content_list_count} 条 / {countSummary(result.content_type_counts)}
                </dd>
                <dt>sidecar blocks</dt>
                <dd>{result.sidecar.block_count} 条</dd>
                <dt>语义 chunk 预览</dt>
                <dd>{result.semantic_chunks.length} 条</dd>
                <dt>一致性检查</dt>
                <dd>{result.checks.content_matches_blocks_join ? "通过" : "未通过"}</dd>
                <dt>blockid 映射</dt>
                <dd>{result.checks.chunks_have_blockids ? "完整" : `缺失 ${result.checks.missing_blockid_count} 条`}</dd>
                <dt>sidecar 文件</dt>
                <dd>{result.sidecar.files.map((file) => file.name).join(" / ") || "无"}</dd>
              </dl>
            ) : (
              <p>运行后展示真实解析产物和 sidecar 文件。</p>
            )}
          </section>
        </aside>

        <main className="sidecar-poc-main">
          <section className="result-panel sidecar-poc-panel">
            <div className="panel-title-row">
              <div>
                <span>RAG-Anything / MinerU</span>
                <h2>content_list 预览</h2>
              </div>
              <strong>{result ? `${result.content_list_count} 条` : "等待运行"}</strong>
            </div>
            <div className="sidecar-list">
              {result?.content_list_preview.length ? (
                result.content_list_preview.map((item) => (
                  <article className="sidecar-row" key={`${item.index}-${item.type}`}>
                    <span>
                      #{item.index + 1} / {item.type} / 第 {item.page_idx === null || item.page_idx === undefined ? "-" : item.page_idx + 1} 页
                    </span>
                    <p>{item.text || "该解析块没有可展示文本。"}</p>
                  </article>
                ))
              ) : (
                <p>运行 POC 后展示上游返回的 content_list 顺序。</p>
              )}
            </div>
          </section>

          <section className="result-panel sidecar-poc-panel">
            <div className="panel-title-row">
              <div>
                <span>LightRAG sidecar</span>
                <h2>sidecar block 预览</h2>
              </div>
              <strong>{result ? `${result.sidecar.block_count} 条` : "等待运行"}</strong>
            </div>
            <div className="sidecar-list">
              {result?.sidecar.blocks.length ? (
                result.sidecar.blocks.map((block, index) => (
                  <BlockCard
                    key={block.blockid}
                    block={block}
                    index={index}
                    active={selectedBlock?.blockid === block.blockid}
                    onSelect={() => setSelectedBlockId(block.blockid)}
                  />
                ))
              ) : (
                <p>这里展示 LightRAG sidecar 的 blocks.jsonl 内容。</p>
              )}
            </div>
          </section>
        </main>

        <aside className="sidecar-poc-chunks">
          <section className="result-panel sidecar-poc-panel">
            <div className="panel-title-row">
              <div>
                <span>POC chunk 预览</span>
                <h2>sidecar block 语义段</h2>
              </div>
              <strong>{result ? `${result.semantic_chunks.length} 条` : "等待运行"}</strong>
            </div>
            <div className="sidecar-list">
              {result?.semantic_chunks.length ? (
                result.semantic_chunks.map((chunk) => (
                  <ChunkCard
                    key={chunk.id}
                    chunk={chunk}
                    active={selectedChunk?.id === chunk.id}
                    onSelect={() => setSelectedChunkId(chunk.id)}
                  />
                ))
              ) : (
                <p>这里用于验证 sidecar 输出能否作为 LightRAG 后续 chunk/index 的事实源，不代表最终入库 chunk。</p>
              )}
            </div>
          </section>
        </aside>
      </div>
    </section>
  );
}
