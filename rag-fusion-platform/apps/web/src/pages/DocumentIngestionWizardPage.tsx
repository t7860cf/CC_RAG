import { useEffect, useMemo, useState } from "react";
import { useWorkbench } from "../app/providers";
import {
  confirmIndex,
  generateProfile,
  getSourceBlocks,
  getTraceableChunks,
  parsePreview,
  reparseDocumentVersion,
  uploadForIngestion,
  type DocumentAsset,
  type ExistingDocumentVersion,
  type FileProfile,
  type IngestionTask,
  type OriginalViewBlock,
  type OriginalViewMapping,
  type ParsePreviewResponse,
  type Recommendation,
  type SourceBlock,
  type TraceableChunk,
  type UploadIngestionResponse,
} from "../api/ingestion";
import { ApiError, DEFAULT_API_BASE } from "../api/client";
import { FileProfilePanel } from "../components/ingestion/FileProfilePanel";
import { SourcePreviewPanel } from "../components/ingestion/SourcePreviewPanel";
import { StructuredAssetPanel } from "../components/ingestion/StructuredAssetPanel";
import { TraceableChunkPanel } from "../components/ingestion/TraceableChunkPanel";
import { listKnowledgeBases, type KnowledgeBaseRecord } from "../api/knowledgeBases";
import { getDocument } from "../api/documents";

function normalizeChunks(responseChunks?: TraceableChunk[], fallbackChunks?: TraceableChunk[]) {
  return responseChunks?.length ? responseChunks : fallbackChunks || [];
}

function toAbsoluteApiUrl(url?: string | null) {
  if (!url) return null;
  if (/^https?:\/\//i.test(url)) return url;
  return `${DEFAULT_API_BASE}${url}`;
}

function normalizeOriginalView(
  response: ParsePreviewResponse,
  sourceBlocks: SourceBlock[],
  assets: DocumentAsset[]
): OriginalViewBlock[] {
  const original_view = response.original_view;
  if (Array.isArray(original_view) && original_view.length) return normalizeOriginalItems(original_view);
  if (!Array.isArray(original_view) && original_view?.items?.length) {
    return mergeOriginalViewMappings(normalizeOriginalItems(original_view.items), original_view.mappings || []);
  }
  if (!Array.isArray(original_view) && original_view?.blocks?.length) {
    return mergeOriginalViewMappings(normalizeOriginalItems(original_view.blocks), original_view.mappings || []);
  }
  if (response.content_list?.length) return normalizeOriginalItems(response.content_list);
  return sourceBlocksToOriginalView(sourceBlocks, assets);
}

function originalKind(type?: string, fallback?: OriginalViewBlock["kind"]): OriginalViewBlock["kind"] {
  if (type === "table") return "table";
  if (type === "image_placeholder" || type === "image") return "image";
  if (type === "heading") return "heading";
  if (type === "equation") return "equation";
  if (type === "page_note") return "page_note";
  return fallback || "paragraph";
}

function normalizeOriginalItems(items: OriginalViewBlock[]): OriginalViewBlock[] {
  return items.map((block) => {
    const type = block.type || block.kind;
    return {
      ...block,
      kind: originalKind(type, block.kind),
      text: block.display || block.text,
    };
  });
}

function mergeOriginalViewMappings(blocks: OriginalViewBlock[], mappings: OriginalViewMapping[]) {
  return blocks.map((block) => {
    const mapping = mappings.find((mapping) => mapping.item_id === block.id);
    if (!mapping) return block;
    return {
      ...block,
      source_block_ids: mapping.source_block_ids || block.source_block_ids || [],
      chunk_ids: mapping.chunk_ids || block.chunk_ids || [],
    };
  });
}

function sourceBlocksToOriginalView(sourceBlocks: SourceBlock[], assets: DocumentAsset[]): OriginalViewBlock[] {
  return sourceBlocks.map((block) => {
    const asset = block.asset_id ? assets.find((item) => item.id === block.asset_id) : null;
    const kind: OriginalViewBlock["kind"] =
      block.block_type === "table"
        ? "table"
        : block.block_type === "image"
          ? "image"
          : block.block_type === "equation"
            ? "equation"
            : block.block_type === "header" || block.block_type === "footer" || block.block_type === "page_number"
              ? "page_note"
              : "paragraph";
    return {
      id: block.id,
      kind,
      page_idx: block.page_idx,
      text: block.text,
      caption: asset?.caption,
      ocr_text: asset?.ocr_text,
      table: asset?.table_json || asset?.table,
      source_block_ids: [block.id],
      chunk_ids: block.source_chunk_ids || [],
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

function normalizeExistingVersion(response: UploadIngestionResponse): ExistingDocumentVersion | null {
  const context = response.duplicate_context;
  if (context) {
    const document = context.document || {};
    return {
      document_id: document.id || response.duplicate_document_id || response.document_id || null,
      has_profile: Boolean(response.profile || response.recommendation || document.status),
      has_parsed: Boolean(context.has_parse_result),
      has_indexed: Boolean(context.is_indexed),
      profile: response.profile || null,
      recommendation: response.recommendation || null,
      task: response.task || null,
    };
  }
  return response.existing_version || response.existing_document || null;
}

function formatUserError(error: unknown, fallback: string) {
  const raw = error instanceof Error ? error.message : "";
  if (!raw) return fallback;
  if (/bad request|400/i.test(raw)) return `${fallback}：请求内容不符合入库要求，请检查文件或稍后重试。`;
  if (/duplicate/i.test(raw)) return "该文件已存在，请选择使用已有版本、重新解析当前版本，或取消/更换文件。";
  if (/network|fetch/i.test(raw)) return `${fallback}：网络连接异常，请稍后重试。`;
  return `${fallback}：${raw}`;
}

function isParseFailedResponse(response: ParsePreviewResponse) {
  return response.task?.status === "failed" || Boolean(response.task?.error || response.task?.error_message);
}

function parsePreviewTaskError(task?: IngestionTask | null) {
  const raw = task?.error || task?.error_message || task?.message || "解析预览失败";
  if (/LibreOffice|soffice/i.test(raw)) {
    return "DOCX/Office 文档解析需要 LibreOffice。当前环境没有找到 soffice，请先安装 LibreOffice 或先转成 PDF 后上传。";
  }
  return raw;
}

function formatElapsedSeconds(value?: number | null) {
  if (value === null || value === undefined) return "";
  if (value < 60) return `${value.toFixed(value < 10 ? 1 : 0)} 秒`;
  return `${Math.floor(value / 60)} 分 ${Math.round(value % 60)} 秒`;
}

function isIndexedStatus(status?: string | null) {
  return ["indexed", "processed", "completed", "succeeded"].includes(String(status || "").toLowerCase());
}

function wait(ms: number) {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

export function DocumentIngestionWizardPage() {
  const { knowledgeBaseId, setKnowledgeBaseId } = useWorkbench();
  const [knowledgeBases, setKnowledgeBases] = useState<KnowledgeBaseRecord[]>([]);
  const [selectedKnowledgeBaseId, setSelectedKnowledgeBaseId] = useState(knowledgeBaseId);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [documentId, setDocumentId] = useState("");
  const [duplicateDocumentId, setDuplicateDocumentId] = useState<string | null>(null);
  const [existingVersion, setExistingVersion] = useState<ExistingDocumentVersion | null>(null);
  const [replaceExisting, setReplaceExisting] = useState(false);
  const [profile, setProfile] = useState<FileProfile | null>(null);
  const [recommendation, setRecommendation] = useState<Recommendation | null>(null);
  const [originalView, setOriginalView] = useState<OriginalViewBlock[]>([]);
  const [sourceDocumentUrl, setSourceDocumentUrl] = useState<string | null>(null);
  const [sourceViewLabel, setSourceViewLabel] = useState("解析文本视图");
  const [sourceViewNote, setSourceViewNote] = useState(
    "滚动阅读解析文本视图；页段标记来自原始文档位置，内容以解析器输出为准。"
  );
  const [chunks, setChunks] = useState<TraceableChunk[]>([]);
  const [assets, setAssets] = useState<DocumentAsset[]>([]);
  const [selectedOriginalId, setSelectedOriginalId] = useState<string | null>(null);
  const [selectedChunkId, setSelectedChunkId] = useState<string | null>(null);
  const [hoveredOriginalId, setHoveredOriginalId] = useState<string | null>(null);
  const [hoveredChunkId, setHoveredChunkId] = useState<string | null>(null);
  const [task, setTask] = useState<IngestionTask | null>(null);
  const [isUploading, setIsUploading] = useState(false);
  const [isProfiling, setIsProfiling] = useState(false);
  const [isParsing, setIsParsing] = useState(false);
  const [isConfirming, setIsConfirming] = useState(false);
  const [hasGeneratedProfile, setHasGeneratedProfile] = useState(false);
  const [errorMessage, setErrorMessage] = useState("");
  const [statusMessage, setStatusMessage] = useState("");

  const selectedChunk = chunks.find((chunk) => chunk.id === selectedChunkId) || null;
  const hoveredChunk = chunks.find((chunk) => chunk.id === hoveredChunkId) || null;
  const selectedChunkOriginalIds = getOriginalIdsForChunk(selectedChunk, originalView);
  const hoveredChunkOriginalIds = getOriginalIdsForChunk(hoveredChunk, originalView);
  const linkedChunkIds = useMemo(() => {
    const activeOriginalIds = [selectedOriginalId, hoveredOriginalId].filter(Boolean) as string[];
    if (!activeOriginalIds.length) return [];
    return chunks
      .filter((chunk) => activeOriginalIds.some((originalId) => findChunkForOriginal(originalId, [chunk], originalView)))
      .map((chunk) => chunk.id);
  }, [chunks, hoveredOriginalId, originalView, selectedOriginalId]);
  const hasTraceableChunks = chunks.length > 0 && chunks.every((chunk) => chunk.source_block_ids?.length);
  const isDuplicatePending = Boolean(duplicateDocumentId);
  const isIndexingSubmitted =
    task?.user_stage === "indexing" || (task?.stage === "index_processing" && task?.status === "running");
  const canGenerateProfile = Boolean(selectedKnowledgeBaseId && documentId) && !isDuplicatePending && !isProfiling;
  const canParse = Boolean(selectedKnowledgeBaseId && documentId && hasGeneratedProfile) && !isDuplicatePending && !isParsing;
  const canConfirmIndex = Boolean(selectedKnowledgeBaseId) && hasTraceableChunks && !isConfirming && !isIndexingSubmitted;
  const actionMode = hasTraceableChunks ? "confirm" : hasGeneratedProfile ? "parse" : "profile";
  const isPrimaryDisabled = actionMode === "confirm" ? !canConfirmIndex : actionMode === "parse" ? !canParse : !canGenerateProfile;
  const primaryLabel =
    actionMode === "confirm"
      ? isIndexingSubmitted
        ? "入库处理中"
        : isConfirming
          ? "提交中"
          : "确认入库"
      : actionMode === "parse"
        ? isParsing
          ? "解析中"
          : "解析预览"
        : isProfiling
          ? "画像生成中"
          : "生成文件画像";

  useEffect(() => {
    let active = true;
    listKnowledgeBases()
      .then((records) => {
        if (!active) return;
        setKnowledgeBases(records);
        if (!records.some((item) => item.id === selectedKnowledgeBaseId) && records[0]) {
          handleSelectKnowledgeBase(records[0].id);
        }
      })
      .catch((error) => {
        if (!active) return;
        setErrorMessage(error instanceof Error ? error.message : "知识库列表加载失败");
      });
    return () => {
      active = false;
    };
  }, []);

  function resetPreviewState() {
    setOriginalView([]);
    setSourceDocumentUrl(null);
    setSourceViewLabel("解析文本视图");
    setSourceViewNote("滚动阅读解析文本视图；页段标记来自原始文档位置，内容以解析器输出为准。");
    setChunks([]);
    setAssets([]);
    setSelectedOriginalId(null);
    setSelectedChunkId(null);
    setHoveredOriginalId(null);
    setHoveredChunkId(null);
  }

  function handleSelectKnowledgeBase(value: string) {
    setSelectedKnowledgeBaseId(value);
    setKnowledgeBaseId(value);
    setSelectedFile(null);
    setDocumentId("");
    setDuplicateDocumentId(null);
    setExistingVersion(null);
    setReplaceExisting(false);
    setProfile(null);
    setRecommendation(null);
    setTask(null);
    setHasGeneratedProfile(false);
    setStatusMessage("");
    setErrorMessage("");
    resetPreviewState();
  }

  async function handleUploadForIngestion() {
    if (!selectedFile) {
      setErrorMessage("请选择一个要入库的文件。");
      return;
    }
    if (!selectedKnowledgeBaseId) {
      setErrorMessage("请先选择目标知识库。");
      return;
    }

    try {
      setIsUploading(true);
      setErrorMessage("");
      setStatusMessage("");
      resetPreviewState();
      const response = await uploadForIngestion(selectedKnowledgeBaseId, selectedFile);
      const nextExistingVersion = normalizeExistingVersion(response);
      const nextDocumentId = response.document_id || response.duplicate_document_id || nextExistingVersion?.document_id || "";
      setDocumentId(nextDocumentId);
      setDuplicateDocumentId(response.duplicate ? nextDocumentId || null : null);
      setExistingVersion(nextExistingVersion);
      setReplaceExisting(false);
      setProfile(response.profile || nextExistingVersion?.profile || null);
      setRecommendation(nextExistingVersion?.recommendation || null);
      setTask(response.task || nextExistingVersion?.task || null);
      setHasGeneratedProfile(Boolean(nextExistingVersion?.has_profile && nextExistingVersion?.recommendation));
      setStatusMessage(response.duplicate ? "该文件已存在，请选择下一步处理方式。" : "文件已上传，请生成文件画像。");
    } catch (error) {
      setErrorMessage(formatUserError(error, "上传文件失败"));
    } finally {
      setIsUploading(false);
    }
  }

  async function handleGenerateProfile() {
    if (!documentId) {
      setErrorMessage("请先上传文件。");
      return;
    }
    if (!selectedKnowledgeBaseId) {
      setErrorMessage("请先选择目标知识库。");
      return;
    }

    try {
      setIsProfiling(true);
      setErrorMessage("");
      const response = await generateProfile(selectedKnowledgeBaseId, documentId);
      setTask(response.task || null);
      if (isParseFailedResponse(response)) {
        setErrorMessage(parsePreviewTaskError(response.task));
        setStatusMessage("");
        return;
      }
      setProfile(response.profile || profile);
      setRecommendation(response.recommendation || recommendation);
      setHasGeneratedProfile(true);
      setStatusMessage("文件画像已生成：已调用上游解析并缓存同一份解析预览事实源，请继续查看解析预览缓存。");
    } catch (error) {
      setErrorMessage(formatUserError(error, "生成文件画像失败"));
    } finally {
      setIsProfiling(false);
    }
  }

  async function handleParsePreview() {
    if (!documentId) {
      setErrorMessage("请先上传文件。");
      return;
    }
    if (!selectedKnowledgeBaseId) {
      setErrorMessage("请先选择目标知识库。");
      return;
    }
    if (!hasGeneratedProfile) {
      setErrorMessage("请先生成文件画像。");
      return;
    }

    try {
      setIsParsing(true);
      setErrorMessage("");
      const response = await parsePreview(selectedKnowledgeBaseId, documentId);
      setTask(response.task || null);
      if (isParseFailedResponse(response)) {
        resetPreviewState();
        setErrorMessage(parsePreviewTaskError(response.task));
        setStatusMessage("");
        return;
      }
      setProfile(response.profile || profile);
      setRecommendation(response.recommendation || recommendation);
      setHasGeneratedProfile(true);
      const nextAssets = response.assets || [];
      const [sourceBlocks, nextChunks] = await Promise.all([
        response.source_blocks?.length
          ? Promise.resolve(response.source_blocks)
          : getSourceBlocks(selectedKnowledgeBaseId, documentId),
        response.traceable_chunks?.length || response.chunks?.length
          ? Promise.resolve(normalizeChunks(response.traceable_chunks, response.chunks))
          : getTraceableChunks(selectedKnowledgeBaseId, documentId),
      ]);
      const nextOriginalView = normalizeOriginalView(response, sourceBlocks, nextAssets);
      const originalViewEnvelope = Array.isArray(response.original_view) ? null : response.original_view;
      setOriginalView(nextOriginalView);
      setSourceDocumentUrl(toAbsoluteApiUrl(response.source_document_url));
      setSourceViewLabel(response.source_view_label || originalViewEnvelope?.source_view_label || "解析文本视图");
      setSourceViewNote(
        response.source_view_note ||
          originalViewEnvelope?.source_view_note ||
          "滚动阅读解析文本视图；页段标记来自原始文档位置，内容以解析器输出为准。"
      );
      setChunks(nextChunks);
      setAssets(nextAssets);
      setSelectedChunkId(nextChunks[0]?.id || null);
      setSelectedOriginalId(getOriginalIdsForChunk(nextChunks[0] || null, nextOriginalView)[0] || nextOriginalView[0]?.id || null);
      setHoveredOriginalId(null);
      setHoveredChunkId(null);
      setStatusMessage("解析预览已展示缓存，请验收解析文本视图和命中 chunk 段。");
    } catch (error) {
      setErrorMessage(formatUserError(error, "解析预览失败"));
    } finally {
      setIsParsing(false);
    }
  }

  async function handleConfirmIndex() {
    if (!selectedKnowledgeBaseId || !documentId || !canConfirmIndex) {
      setErrorMessage("解析预览生成可追溯 chunks 并人工验收后才能确认入库。");
      return;
    }

    try {
      setIsConfirming(true);
      setErrorMessage("");
      const response = await confirmIndex(selectedKnowledgeBaseId, documentId, replaceExisting);
      const nextTask = response.task || null;
      setTask(nextTask);
      setStatusMessage(
        nextTask?.user_stage === "indexed"
          ? "文档已入库，可到知识库管理查看。"
          : "已提交入库，系统正在后台索引。可到知识库管理查看入库中状态，完成后状态会自动收敛为已入库。"
      );
      if (nextTask?.user_stage !== "indexed") {
        void refreshIndexStatusAfterConfirm(nextTask);
      }
    } catch (error) {
      const payload = error instanceof ApiError && typeof error.payload === "object" && error.payload !== null ? error.payload as { rebuild_required?: boolean } : null;
      if (error instanceof ApiError && error.status === 409 && payload?.rebuild_required) {
        setReplaceExisting(true);
        setErrorMessage("");
        setStatusMessage("检测到 LightRAG 已有旧索引。再次点击确认入库将删除旧索引并重新入库。");
        return;
      }
      setErrorMessage(formatUserError(error, "确认入库失败"));
    } finally {
      setIsConfirming(false);
    }
  }

  async function refreshIndexStatusAfterConfirm(currentTask: IngestionTask | null) {
    if (!selectedKnowledgeBaseId || !documentId) return;
    for (let attempt = 0; attempt < 6; attempt += 1) {
      await wait(attempt === 0 ? 1200 : 2500);
      try {
        const document = await getDocument(selectedKnowledgeBaseId, documentId);
        if (!isIndexedStatus(document.status)) continue;
        setTask({
          ...(currentTask || {}),
          stage: "index_completed",
          status: "succeeded",
          user_stage: "indexed",
          user_message: "Document is indexed.",
        });
        setStatusMessage("文档已入库，可到知识库管理查看。");
        return;
      } catch {
        return;
      }
    }
  }

  function handlePrimaryAction() {
    if (actionMode === "confirm") {
      handleConfirmIndex();
      return;
    }
    if (actionMode === "profile") {
      handleGenerateProfile();
      return;
    }
    handleParsePreview();
  }

  function handleUseExistingVersion() {
    if (!duplicateDocumentId) return;
    setDocumentId(duplicateDocumentId);
    setDuplicateDocumentId(null);
    setReplaceExisting(false);
    setHasGeneratedProfile(Boolean(existingVersion?.has_profile));
    setStatusMessage("已使用已有版本，可继续查看上传前检测并按需解析预览。");
  }

  async function handleReparseExistingVersion() {
    if (!duplicateDocumentId) return;
    if (!window.confirm("确认重新解析并重新入库当前版本？旧索引会在新解析结果可恢复后再切换。")) return;
    try {
      setIsParsing(true);
      setErrorMessage("");
      const operation = await reparseDocumentVersion(selectedKnowledgeBaseId, duplicateDocumentId);
      setDocumentId(duplicateDocumentId);
      setDuplicateDocumentId(null);
      setReplaceExisting(false);
      setTask({
        id: operation.id,
        stage: operation.stage,
        status: operation.status,
        user_stage: operation.status === "succeeded" ? "indexed" : "indexing",
      });
      setStatusMessage(`已创建可恢复的重新解析操作：${operation.stage}。可到知识库管理查看进度。`);
    } catch (error) {
      setErrorMessage(formatUserError(error, "重新解析当前版本失败"));
    } finally {
      setIsParsing(false);
    }
  }

  function handleCancelDuplicate() {
    setSelectedFile(null);
    setDocumentId("");
    setDuplicateDocumentId(null);
    setExistingVersion(null);
    setReplaceExisting(false);
    setHasGeneratedProfile(false);
    resetPreviewState();
    setStatusMessage("已取消本次重复文件处理，请更换文件后重新上传。");
  }

  function handleSelectChunk(chunk: TraceableChunk) {
    setSelectedChunkId(chunk.id);
    setSelectedOriginalId(getOriginalIdsForChunk(chunk, originalView)[0] || null);
  }

  function handleSelectOriginal(originalId: string) {
    setSelectedOriginalId(originalId);
    const relatedChunk = findChunkForOriginal(originalId, chunks, originalView);
    if (relatedChunk) {
      setSelectedChunkId(relatedChunk.id);
    }
  }

  return (
    <section className="page ingestion-page">
      <header className="page-header">
        <span>普通用户主流程</span>
        <h1>文档入库</h1>
        <p>上传文件、生成文件画像、解析预览、确认入库。上传后先完成入库前检查；生成画像会调用上游解析并缓存同一份解析预览事实源，解析预览只是展示缓存。</p>
      </header>

      <div className="ingestion-workbench">
        <aside className="ingestion-control-column">
          <section className="control-section upload-section">
            <h2>上传文件</h2>
            <label className="field">
              <span>目标知识库</span>
              <select
                value={selectedKnowledgeBaseId}
                onChange={(event) => handleSelectKnowledgeBase(event.target.value)}
              >
                {!knowledgeBases.length ? <option value={selectedKnowledgeBaseId}>{selectedKnowledgeBaseId || "暂无知识库"}</option> : null}
                {knowledgeBases.map((item) => (
                  <option value={item.id} key={item.id}>
                    {item.name || item.id}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>选择单个文件</span>
              <input type="file" onChange={(event) => setSelectedFile(event.target.files?.[0] || null)} />
            </label>
            <button type="button" onClick={handleUploadForIngestion} disabled={isUploading || !selectedKnowledgeBaseId}>
              {isUploading ? "上传中" : "上传文件"}
            </button>
            {selectedFile ? <p>已选择：{selectedFile.name}</p> : null}
            {duplicateDocumentId ? (
              <div className="duplicate-panel">
                <strong>该文件已存在</strong>
                <dl className="duplicate-status-grid">
                  <div>
                    <dt>已有版本状态</dt>
                    <dd>{existingVersion?.document_id ? "已找到" : "等待确认"}</dd>
                  </div>
                  <div>
                    <dt>是否已检测</dt>
                    <dd>{existingVersion?.has_profile ? "是" : "否"}</dd>
                  </div>
                  <div>
                    <dt>是否已解析</dt>
                    <dd>{existingVersion?.has_parsed ? "是" : "否"}</dd>
                  </div>
                  <div>
                    <dt>是否已入库</dt>
                    <dd>{existingVersion?.has_indexed ? "是" : "否"}</dd>
                  </div>
                </dl>
                <div className="duplicate-actions">
                  <button type="button" onClick={handleUseExistingVersion}>
                    使用已有版本
                  </button>
                  <button type="button" onClick={handleReparseExistingVersion} disabled={isParsing}>
                    重新解析当前版本
                  </button>
                  <button type="button" onClick={handleCancelDuplicate}>
                    取消/更换文件
                  </button>
                </div>
              </div>
            ) : null}
          </section>

          <section className="control-section profile-section">
            <h2>上传前检测与上游画像</h2>
            <FileProfilePanel profile={profile} recommendation={recommendation} showUpstreamProfile={hasGeneratedProfile && !isDuplicatePending} />
          </section>

          <section className="control-section action-section">
            <h2>{actionMode === "confirm" ? "确认入库" : actionMode === "parse" ? "解析预览" : "生成文件画像"}</h2>
            <p>
              {actionMode === "confirm"
                ? "解析预览已完成，确认后提交原始文件和上游解析缓存给 LightRAG；最终索引 chunk 以入库完成后的结果为准。"
                : actionMode === "parse"
                  ? "解析预览只展示已缓存的同一份解析预览事实源，并在中栏与右栏展示结果。"
                  : "点击生成文件画像会调用上游解析并缓存同一份解析预览事实源；解析预览只是展示缓存。"}
            </p>
            <button type="button" className="primary-action" onClick={handlePrimaryAction} disabled={isPrimaryDisabled}>
              {primaryLabel}
            </button>
            {task?.elapsed_seconds !== null && task?.elapsed_seconds !== undefined ? (
              <p className="success-text">真实耗时：{formatElapsedSeconds(task.elapsed_seconds)}</p>
            ) : null}
            {!hasTraceableChunks && chunks.length ? <p className="error-text">存在缺少来源映射的 chunk。</p> : null}
            {statusMessage ? <p>{statusMessage}</p> : null}
            {errorMessage ? <p className="error-text">{errorMessage}</p> : null}
          </section>
        </aside>

        <main className="ingestion-document-column">
          <SourcePreviewPanel
            blocks={originalView}
            sourceDocumentUrl={sourceDocumentUrl}
            sourceViewLabel={sourceViewLabel}
            sourceViewNote={sourceViewNote}
            selectedOriginalId={selectedOriginalId}
            hoveredOriginalId={hoveredOriginalId}
            selectedChunkOriginalIds={selectedChunkOriginalIds}
            hoveredChunkOriginalIds={hoveredChunkOriginalIds}
            onSelectOriginal={handleSelectOriginal}
            onHoverOriginal={setHoveredOriginalId}
          />
        </main>

        <aside className="ingestion-chunk-column">
          <TraceableChunkPanel
            chunks={chunks}
            selectedChunkId={selectedChunkId}
            hoveredChunkId={hoveredChunkId}
            linkedChunkIds={linkedChunkIds}
            onSelectChunk={handleSelectChunk}
            onHoverChunk={setHoveredChunkId}
          />
          <StructuredAssetPanel assets={assets} />
        </aside>
      </div>
    </section>
  );
}
