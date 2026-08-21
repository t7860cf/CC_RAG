import { useEffect, useMemo, useState } from "react";
import { useWorkbench } from "../app/providers";
import {
  deleteDocument,
  getDocument,
  getDocumentChunks,
  getDocumentSummary,
  getLifecycleOperation,
  listDocumentsPage,
  reindexDocument,
  reparseDocument,
  replaceDocument,
  retryLifecycleOperation,
  type DocumentChunk,
  type DocumentRecord,
  type LifecycleOperation,
} from "../api/documents";
import { getSourceBlocks, type OriginalViewBlock, type SourceBlock, type TraceableChunk } from "../api/ingestion";
import {
  createKnowledgeBase,
  deleteKnowledgeBase,
  listKnowledgeBases,
  type KnowledgeBaseRecord,
} from "../api/knowledgeBases";
import { SourcePreviewPanel } from "../components/ingestion/SourcePreviewPanel";
import { TraceableChunkPanel } from "../components/ingestion/TraceableChunkPanel";
import { readableSourceText } from "../utils/readableSourceText";

type KnowledgeBaseSummary = {
  documents: DocumentRecord[];
  indexedCount: number;
  chunkCount: number;
  total: number;
  limit: number;
  offset: number;
};

const DOCUMENT_PAGE_SIZE = 50;

function wait(milliseconds: number) {
  return new Promise((resolve) => window.setTimeout(resolve, milliseconds));
}

function statusLabel(status?: string) {
  const labels: Record<string, string> = {
    uploaded: "已上传",
    profile: "已生成上传前检测",
    profiled: "已生成上传前检测",
    preview_ready: "解析预览完成",
    submitted: "已提交",
    processed: "已处理",
    indexed: "已入库",
    indexing: "入库中",
    deleting: "删除中",
    superseded: "历史版本",
    recovery_required: "需要恢复",
    failed: "失败",
  };
  return status ? labels[status] || status : "-";
}

function formatDate(value?: string | null) {
  if (!value) return "-";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("zh-CN", { hour12: false });
}

function formatBytes(value?: number) {
  if (!value) return "-";
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / 1024 / 1024).toFixed(1)} MB`;
}

function isKnowledgeBaseVisibleDocument(document: DocumentRecord) {
  const status = (document.status || "").toLowerCase();
  if (["indexed", "processed", "completed", "succeeded"].includes(status)) return true;
  return status === "indexing" && Boolean(document.chunk_count);
}

function chunkText(chunk?: DocumentChunk | null) {
  if (!chunk) return "";
  const rawText = chunk.content || chunk.text || "";
  return readableSourceText(chunk) || readableSourceText(rawText);
}

function sourceBlockKind(blockType?: string): OriginalViewBlock["kind"] {
  if (blockType === "table") return "table";
  if (blockType === "image") return "image";
  if (blockType === "equation") return "equation";
  if (blockType === "header" || blockType === "footer" || blockType === "page_number") return "page_note";
  return "paragraph";
}

function sourceBlocksToOriginalView(sourceBlocks: SourceBlock[]): OriginalViewBlock[] {
  return sourceBlocks.map((block) => ({
    id: block.id,
    kind: sourceBlockKind(block.block_type),
    page_idx: block.page_idx,
    text: block.text,
    source_block_ids: [block.id],
    chunk_ids: block.source_chunk_ids || [],
  }));
}

function documentChunksToTraceableChunks(chunks: DocumentChunk[]): TraceableChunk[] {
  return chunks.map((chunk) => {
    const text = chunkText(chunk);
    return {
      id: chunk.id,
      chunk_index: chunk.chunk_index,
      text,
      char_count: chunk.char_count || text.length,
      source_type: chunk.source_type || chunk.source_name || "text",
      source_block_ids: chunk.source_block_ids || [],
      page_start: chunk.page_start,
      page_end: chunk.page_end,
      quality_flags: chunk.quality_flags || [],
    };
  });
}

function getOriginalIdsForChunk(chunk: TraceableChunk | null, originalView: OriginalViewBlock[]) {
  if (!chunk) return [];
  return originalView
    .filter((block) => {
      if (block.chunk_ids?.includes(chunk.id)) return true;
      if (chunk.source_block_ids?.includes(block.id)) return true;
      return block.source_block_ids?.some((sourceId) => chunk.source_block_ids?.includes(sourceId));
    })
    .map((block) => block.id);
}

function findChunkForOriginal(originalId: string, chunks: TraceableChunk[], originalView: OriginalViewBlock[]) {
  const original = originalView.find((block) => block.id === originalId);
  return chunks.find((chunk) => {
    if (original?.chunk_ids?.includes(chunk.id)) return true;
    if (chunk.source_block_ids?.includes(originalId)) return true;
    return original?.source_block_ids?.some((sourceId) => chunk.source_block_ids?.includes(sourceId));
  });
}

export function KnowledgeBasesPage() {
  const { knowledgeBaseId, setKnowledgeBaseId } = useWorkbench();
  const [knowledgeBases, setKnowledgeBases] = useState<KnowledgeBaseRecord[]>([]);
  const [summaryByKnowledgeBaseId, setSummaryByKnowledgeBaseId] = useState<Record<string, KnowledgeBaseSummary>>({});
  const [selectedKnowledgeBaseId, setSelectedKnowledgeBaseId] = useState(knowledgeBaseId);
  const [selectedDocumentId, setSelectedDocumentId] = useState("");
  const [selectedDocument, setSelectedDocument] = useState<DocumentRecord | null>(null);
  const [documentChunks, setDocumentChunks] = useState<DocumentChunk[]>([]);
  const [documentSourceBlocks, setDocumentSourceBlocks] = useState<SourceBlock[]>([]);
  const [chunkCompareOpen, setChunkCompareOpen] = useState(false);
  const [selectedOriginalId, setSelectedOriginalId] = useState<string | null>(null);
  const [selectedChunkId, setSelectedChunkId] = useState<string | null>(null);
  const [hoveredOriginalId, setHoveredOriginalId] = useState<string | null>(null);
  const [hoveredChunkId, setHoveredChunkId] = useState<string | null>(null);
  const [newKnowledgeBaseId, setNewKnowledgeBaseId] = useState("");
  const [documentPageOffset, setDocumentPageOffset] = useState(0);
  const [activeOperation, setActiveOperation] = useState<LifecycleOperation | null>(null);
  const [operationBusy, setOperationBusy] = useState(false);
  const [statusMessage, setStatusMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");

  const currentSummary = summaryByKnowledgeBaseId[selectedKnowledgeBaseId];
  const indexedDocuments = useMemo(
    () => (currentSummary?.documents || []).filter(isKnowledgeBaseVisibleDocument),
    [currentSummary]
  );
  const originalView = useMemo(() => sourceBlocksToOriginalView(documentSourceBlocks), [documentSourceBlocks]);
  const traceableChunks = useMemo(() => documentChunksToTraceableChunks(documentChunks), [documentChunks]);
  const selectedChunk = useMemo(
    () => traceableChunks.find((chunk) => chunk.id === selectedChunkId) || traceableChunks[0] || null,
    [selectedChunkId, traceableChunks]
  );
  const hoveredChunk = traceableChunks.find((chunk) => chunk.id === hoveredChunkId) || null;
  const selectedChunkOriginalIds = getOriginalIdsForChunk(selectedChunk, originalView);
  const hoveredChunkOriginalIds = getOriginalIdsForChunk(hoveredChunk, originalView);
  const linkedChunkIds = useMemo(() => {
    const activeOriginalIds = [selectedOriginalId, hoveredOriginalId].filter(Boolean) as string[];
    if (!activeOriginalIds.length) return [];
    return traceableChunks
      .filter((chunk) => activeOriginalIds.some((originalId) => findChunkForOriginal(originalId, [chunk], originalView)))
      .map((chunk) => chunk.id);
  }, [hoveredOriginalId, originalView, selectedOriginalId, traceableChunks]);

  async function loadDocumentsForKnowledgeBase(nextId: string, offset = documentPageOffset) {
    const [page, summary] = await Promise.all([
      listDocumentsPage(nextId, DOCUMENT_PAGE_SIZE, offset),
      getDocumentSummary(nextId),
    ]);
    return {
      documents: page.items,
      indexedCount: summary.indexed_count,
      chunkCount: summary.chunk_count,
      total: page.total,
      limit: page.limit,
      offset: page.offset,
    };
  }

  async function loadAndSetKnowledgeBaseSummary(nextId: string, offset = documentPageOffset) {
    const summary = await loadDocumentsForKnowledgeBase(nextId, offset);
    setSummaryByKnowledgeBaseId((current) => ({
      ...current,
      [nextId]: summary,
    }));
    return summary;
  }

  async function refreshKnowledgeBases(nextSelectedId = selectedKnowledgeBaseId) {
    try {
      setErrorMessage("");
      const records = await listKnowledgeBases();
      setKnowledgeBases(records);
      const effectiveSelectedId = records.some((item) => item.id === nextSelectedId) ? nextSelectedId : records[0]?.id || "";
      if (effectiveSelectedId && effectiveSelectedId !== selectedKnowledgeBaseId) {
        handleSelectKnowledgeBase(effectiveSelectedId, false);
      }
      if (effectiveSelectedId) {
        await loadAndSetKnowledgeBaseSummary(effectiveSelectedId);
      }
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "知识库加载失败");
    }
  }

  async function refreshSelectedDocument(nextDocumentId = selectedDocumentId) {
    if (!selectedKnowledgeBaseId || !nextDocumentId) {
      setSelectedDocument(null);
      setDocumentChunks([]);
      setDocumentSourceBlocks([]);
      setSelectedChunkId(null);
      setSelectedOriginalId(null);
      setHoveredOriginalId(null);
      setHoveredChunkId(null);
      setChunkCompareOpen(false);
      return;
    }
    try {
      setErrorMessage("");
      const detail = await getDocument(selectedKnowledgeBaseId, nextDocumentId);
      const chunkLimit = Math.max(detail.chunk_count || 100, 100);
      const [chunks, sourceBlocks] = await Promise.all([
        getDocumentChunks(selectedKnowledgeBaseId, nextDocumentId, "", chunkLimit),
        getSourceBlocks(selectedKnowledgeBaseId, nextDocumentId),
      ]);
      setSelectedDocument(detail);
      setDocumentChunks(chunks);
      setDocumentSourceBlocks(sourceBlocks);
      setSelectedChunkId(chunks[0]?.id || null);
      setSelectedOriginalId(null);
      setHoveredOriginalId(null);
      setHoveredChunkId(null);
      setChunkCompareOpen(false);
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "文档详情加载失败");
    }
  }

  useEffect(() => {
    refreshKnowledgeBases(knowledgeBaseId);
  }, []);

  useEffect(() => {
    if (!selectedDocumentId && indexedDocuments[0]) {
      setSelectedDocumentId(indexedDocuments[0].id);
      return;
    }
    if (selectedDocumentId && !indexedDocuments.some((item) => item.id === selectedDocumentId)) {
      setSelectedDocumentId(indexedDocuments[0]?.id || "");
    }
  }, [indexedDocuments, selectedDocumentId]);

  useEffect(() => {
    refreshSelectedDocument(selectedDocumentId);
  }, [selectedKnowledgeBaseId, selectedDocumentId]);

  function handleSelectKnowledgeBase(nextId: string, shouldLoadSummary = true) {
    setSelectedKnowledgeBaseId(nextId);
    setKnowledgeBaseId(nextId);
    setSelectedDocumentId("");
    setSelectedDocument(null);
    setDocumentChunks([]);
    setDocumentSourceBlocks([]);
    setSelectedChunkId(null);
    setSelectedOriginalId(null);
    setHoveredOriginalId(null);
    setHoveredChunkId(null);
    setChunkCompareOpen(false);
    setDocumentPageOffset(0);
    setActiveOperation(null);
    if (shouldLoadSummary) {
      void loadAndSetKnowledgeBaseSummary(nextId, 0).catch((error) => {
        setErrorMessage(error instanceof Error ? error.message : "知识库文档加载失败");
      });
    }
  }

  async function handleCreateKnowledgeBase() {
    const nextId = newKnowledgeBaseId.trim();
    if (!nextId) {
      setErrorMessage("请输入知识库 ID");
      return;
    }
    try {
      setErrorMessage("");
      const created = await createKnowledgeBase(nextId);
      setNewKnowledgeBaseId("");
      setStatusMessage(`已创建知识库：${created.name || created.id}`);
      handleSelectKnowledgeBase(created.id);
      await refreshKnowledgeBases(created.id);
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "创建知识库失败");
    }
  }

  async function handleDeleteKnowledgeBase() {
    if (!selectedKnowledgeBaseId) return;
    const confirmed = window.confirm(`确认删除知识库 ${selectedKnowledgeBaseId}？系统会清理上游索引、源文件和专属运行目录，并保留审计记录。`);
    if (!confirmed) return;
    try {
      setErrorMessage("");
      const operation = await deleteKnowledgeBase(selectedKnowledgeBaseId);
      const completed = await watchLifecycleOperation(operation as LifecycleOperation, "知识库删除");
      setSelectedDocumentId("");
      setSelectedDocument(null);
      setDocumentChunks([]);
      setDocumentSourceBlocks([]);
      setSelectedChunkId(null);
      setSelectedOriginalId(null);
      setHoveredOriginalId(null);
      setHoveredChunkId(null);
      setChunkCompareOpen(false);
      if (completed.status === "succeeded") await refreshKnowledgeBases("");
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "删除知识库失败");
    }
  }

  async function watchLifecycleOperation(operation: LifecycleOperation, label: string) {
    let current = operation;
    setActiveOperation(current);
    setStatusMessage(`${label}：${current.stage}`);
    for (let attempt = 0; attempt < 120; attempt += 1) {
      if (["succeeded", "failed", "recovery_required"].includes(current.status)) break;
      await wait(1000);
      current = await getLifecycleOperation(selectedKnowledgeBaseId, current.id);
      setActiveOperation(current);
      setStatusMessage(`${label}：${current.stage}`);
    }
    if (current.status === "succeeded") {
      setStatusMessage(`${label}已完成`);
    } else if (current.status === "recovery_required" || current.status === "failed") {
      setErrorMessage(current.error_message || `${label}需要恢复`);
    }
    return current;
  }

  async function runDocumentOperation(
    label: string,
    command: () => Promise<LifecycleOperation>,
  ) {
    if (!selectedDocument || operationBusy) return;
    if (!window.confirm(`确认${label}“${selectedDocument.title || selectedDocument.id}”？`)) return;
    try {
      setOperationBusy(true);
      setErrorMessage("");
      const completed = await watchLifecycleOperation(await command(), label);
      if (completed.status === "succeeded") {
        await loadAndSetKnowledgeBaseSummary(selectedKnowledgeBaseId, documentPageOffset);
        if (label !== "删除文档") await refreshSelectedDocument(selectedDocument.id);
      }
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : `${label}失败`);
    } finally {
      setOperationBusy(false);
    }
  }

  async function handleRetryOperation() {
    if (!activeOperation || operationBusy) return;
    try {
      setOperationBusy(true);
      setErrorMessage("");
      const retried = await retryLifecycleOperation(selectedKnowledgeBaseId, activeOperation.id);
      await watchLifecycleOperation(retried, "恢复操作");
      await loadAndSetKnowledgeBaseSummary(selectedKnowledgeBaseId, documentPageOffset);
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "恢复操作失败");
    } finally {
      setOperationBusy(false);
    }
  }

  async function handleDocumentPage(nextOffset: number) {
    setDocumentPageOffset(nextOffset);
    setSelectedDocumentId("");
    await loadAndSetKnowledgeBaseSummary(selectedKnowledgeBaseId, nextOffset);
  }

  function handleOpenChunkCompare() {
    const firstChunk = traceableChunks[0] || null;
    setChunkCompareOpen(true);
    setSelectedChunkId(firstChunk?.id || null);
    setSelectedOriginalId(getOriginalIdsForChunk(firstChunk, originalView)[0] || originalView[0]?.id || null);
    setHoveredOriginalId(null);
    setHoveredChunkId(null);
  }

  function handleSelectChunk(chunk: TraceableChunk) {
    setSelectedChunkId(chunk.id);
    setSelectedOriginalId(getOriginalIdsForChunk(chunk, originalView)[0] || null);
  }

  function handleSelectOriginal(originalId: string) {
    setSelectedOriginalId(originalId);
    const relatedChunk = findChunkForOriginal(originalId, traceableChunks, originalView);
    if (relatedChunk) {
      setSelectedChunkId(relatedChunk.id);
    }
  }

  return (
    <section className="page">
      <header className="page-header">
        <span>知识库后台</span>
        <h1>知识库管理</h1>
        <p>管理知识库、查看已入库文档和索引详情。这里不展示解析中的临时文件，只展示已经可用于检索的文档。</p>
      </header>

      <div className="knowledge-base-management">
        <aside className="kb-list-panel">
          <div className="panel-title-row">
            <div>
              <span>知识库列表</span>
              <h2>{knowledgeBases.length} 个知识库</h2>
            </div>
            <button type="button" onClick={() => refreshKnowledgeBases()}>
              刷新
            </button>
          </div>

          <div className="kb-create-row">
            <input
              value={newKnowledgeBaseId}
              onChange={(event) => setNewKnowledgeBaseId(event.target.value)}
              placeholder="新知识库 ID"
            />
            <button type="button" onClick={handleCreateKnowledgeBase}>
              添加
            </button>
          </div>

          <div className="kb-card-list">
            {knowledgeBases.map((item) => {
              const summary = summaryByKnowledgeBaseId[item.id];
              const selected = item.id === selectedKnowledgeBaseId;
              return (
                <button
                  className={`kb-card${selected ? " selected" : ""}`}
                  type="button"
                  key={item.id}
                  onClick={() => handleSelectKnowledgeBase(item.id)}
                >
                  <strong>{item.name || item.id}</strong>
                  <span>{item.id}</span>
                  <small>
                    已入库 {summary?.indexedCount || 0} 篇 / 最终 chunk {summary?.chunkCount || 0}
                  </small>
                </button>
              );
            })}
          </div>
        </aside>

        <main className="kb-document-list">
          <div className="panel-title-row">
            <div>
              <span>当前知识库</span>
              <h2>{selectedKnowledgeBaseId || "-"}</h2>
            </div>
            <button type="button" className="danger-button" onClick={handleDeleteKnowledgeBase} disabled={!selectedKnowledgeBaseId}>
              删除知识库
            </button>
          </div>

          {statusMessage ? <p className="success-text">{statusMessage}</p> : null}
          {errorMessage ? <p className="error-text">{errorMessage}</p> : null}
          {activeOperation ? (
            <div className="lifecycle-operation-status" aria-live="polite">
              <span>当前操作</span>
              <strong>{activeOperation.stage}</strong>
              <small>状态：{activeOperation.status} · 尝试 {activeOperation.attempt || 1} 次</small>
              {["recovery_required", "failed", "pending_retry"].includes(activeOperation.status) ? (
                <button type="button" onClick={handleRetryOperation} disabled={operationBusy}>
                  继续恢复
                </button>
              ) : null}
            </div>
          ) : null}

          {!indexedDocuments.length ? (
            <p className="muted-text">暂无已入库文档。请先在“文档入库”页面完成解析预览并确认入库。</p>
          ) : (
            <div className="document-card-list">
              {indexedDocuments.map((document) => (
                <button
                  className={`document-row-card${document.id === selectedDocumentId ? " selected" : ""}`}
                  type="button"
                  key={document.id}
                  onClick={() => setSelectedDocumentId(document.id)}
                >
                  <strong>{document.title || document.source_name || document.id}</strong>
                  <span>{document.id}</span>
                  <small>
                    {statusLabel(document.status)} · 最终 chunk {document.chunk_count || 0} · {formatDate(document.processed_at || document.updated_at)}
                  </small>
                </button>
              ))}
            </div>
          )}
          {currentSummary?.total ? (
            <div className="document-pagination" aria-label="文档分页">
              <button
                type="button"
                onClick={() => handleDocumentPage(Math.max(0, documentPageOffset - DOCUMENT_PAGE_SIZE))}
                disabled={documentPageOffset === 0}
              >
                上一页
              </button>
              <span>
                {Math.floor(documentPageOffset / DOCUMENT_PAGE_SIZE) + 1} / {Math.ceil(currentSummary.total / DOCUMENT_PAGE_SIZE)} 页
              </span>
              <button
                type="button"
                onClick={() => handleDocumentPage(documentPageOffset + DOCUMENT_PAGE_SIZE)}
                disabled={documentPageOffset + DOCUMENT_PAGE_SIZE >= currentSummary.total}
              >
                下一页
              </button>
            </div>
          ) : null}
        </main>

        <aside className="kb-detail-panel">
          <div className="panel-title-row">
            <div>
              <span>文档详情</span>
              <h2>{selectedDocument?.title || selectedDocument?.source_name || "未选择文档"}</h2>
            </div>
          </div>

          {selectedDocument ? (
            <>
              <div className="document-lifecycle-actions">
                <button
                  type="button"
                  onClick={() => runDocumentOperation(
                    "重新入库",
                    () => reindexDocument(selectedKnowledgeBaseId, selectedDocument.id),
                  )}
                  disabled={operationBusy}
                >
                  重新入库
                </button>
                <button
                  type="button"
                  onClick={() => runDocumentOperation(
                    "重新解析并入库",
                    () => reparseDocument(selectedKnowledgeBaseId, selectedDocument.id),
                  )}
                  disabled={operationBusy}
                >
                  重新解析
                </button>
                {selectedDocument.supersedes_document_id && !selectedDocument.is_active ? (
                  <button
                    type="button"
                    onClick={() => runDocumentOperation(
                      "启用新版本",
                      () => replaceDocument(selectedKnowledgeBaseId, selectedDocument.id),
                    )}
                    disabled={operationBusy}
                  >
                    启用新版本
                  </button>
                ) : null}
                <button
                  type="button"
                  className="danger-button"
                  onClick={() => runDocumentOperation(
                    "删除文档",
                    () => deleteDocument(selectedKnowledgeBaseId, selectedDocument.id),
                  )}
                  disabled={operationBusy}
                >
                  删除文档
                </button>
              </div>
              <dl className="detail-list">
                <dt>文档 ID</dt>
                <dd>{selectedDocument.id}</dd>
                <dt>状态</dt>
                <dd>{statusLabel(selectedDocument.status)}</dd>
                <dt>文件类型</dt>
                <dd>{selectedDocument.mime_type || "-"}</dd>
                <dt>文件大小</dt>
                <dd>{formatBytes(selectedDocument.file_size)}</dd>
                <dt>最终 chunk 数</dt>
                <dd>{selectedDocument.chunk_count || 0}</dd>
                <dt>最后处理时间</dt>
                <dd>{formatDate(selectedDocument.processed_at || selectedDocument.updated_at)}</dd>
              </dl>

              <section className="kb-quality-card">
                <h3>chunk 质量摘要</h3>
                <div className="quality-grid">
                  <div>
                    <span>总数</span>
                    <strong>{selectedDocument.chunk_quality?.total_chunks ?? selectedDocument.chunk_count ?? "-"}</strong>
                  </div>
                  <div>
                    <span>平均字数</span>
                    <strong>{selectedDocument.chunk_quality?.average_chars ?? "-"}</strong>
                  </div>
                  <div>
                    <span>过短</span>
                    <strong>{selectedDocument.chunk_quality?.short_chunks ?? "-"}</strong>
                  </div>
                  <div>
                    <span>疑似噪声</span>
                    <strong>{selectedDocument.chunk_quality?.possible_noise_chunks ?? "-"}</strong>
                  </div>
                </div>
              </section>

              <section className="kb-chunk-overview">
                <h3>chunk 详情</h3>
                {documentChunks.length ? (
                  <button type="button" className="chunk-compare-button" onClick={handleOpenChunkCompare}>
                    查看 chunk 详情
                  </button>
                ) : (
                  <p className="muted-text">暂无 chunk 详情。</p>
                )}
              </section>
            </>
          ) : (
            <p className="muted-text">从中间列表选择一篇已入库文档查看详情。</p>
          )}
        </aside>
      </div>
      {chunkCompareOpen ? (
        <div className="modal-backdrop" onClick={() => setChunkCompareOpen(false)}>
          <section
            className="chunk-compare-dialog"
            role="dialog"
            aria-modal="true"
            aria-label="chunk 与解析文本对照"
            onClick={(event) => event.stopPropagation()}
          >
            <header className="chunk-compare-header">
              <div>
                <span>chunk 详情</span>
                <h2>{selectedDocument?.title || selectedDocument?.source_name || selectedDocument?.id}</h2>
              </div>
              <button type="button" onClick={() => setChunkCompareOpen(false)}>
                关闭
              </button>
            </header>
            <div className="chunk-compare-body">
              <SourcePreviewPanel
                blocks={originalView}
                selectedOriginalId={selectedOriginalId}
                hoveredOriginalId={hoveredOriginalId}
                selectedChunkOriginalIds={selectedChunkOriginalIds}
                hoveredChunkOriginalIds={hoveredChunkOriginalIds}
                onSelectOriginal={handleSelectOriginal}
                onHoverOriginal={setHoveredOriginalId}
              />
              <TraceableChunkPanel
                chunks={traceableChunks}
                selectedChunkId={selectedChunkId}
                hoveredChunkId={hoveredChunkId}
                linkedChunkIds={linkedChunkIds}
                onSelectChunk={handleSelectChunk}
                onHoverChunk={setHoveredChunkId}
              />
            </div>
          </section>
        </div>
      ) : null}
    </section>
  );
}
