import { useEffect, useState } from "react";
import { useWorkbench } from "../app/providers";
import { getDocument, getDocumentChunks, listDocuments, type DocumentChunk, type DocumentRecord } from "../api/documents";
import {
  getPipelineStatus,
  insertTexts,
  listTasks,
  uploadFile,
  type PipelineStatus,
  type TaskRecord,
} from "../api/indexing";
import { DocumentDetailPanel } from "../components/documents/DocumentDetailPanel";
import { TaskTimeline } from "../components/tasks/TaskTimeline";

const statusLabels: Record<string, string> = {
  submitted: "已提交",
  processing: "处理中",
  running: "运行中",
  processed: "已处理",
  completed: "已完成",
  success: "成功",
  failed: "失败",
};

function formatStatusLabel(status?: string | null) {
  if (!status) return "未知状态";
  return statusLabels[status] || status;
}

export function IndexingPage() {
  const { knowledgeBaseId } = useWorkbench();
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [textContent, setTextContent] = useState("");
  const [sourceName, setSourceName] = useState("manual.txt");
  const [indexingMode, setIndexingMode] = useState<"quick" | "full">("quick");
  const [documents, setDocuments] = useState<DocumentRecord[]>([]);
  const [selectedDocument, setSelectedDocument] = useState<DocumentRecord | null>(null);
  const [chunks, setChunks] = useState<DocumentChunk[]>([]);
  const [tasks, setTasks] = useState<TaskRecord[]>([]);
  const [pipelineStatus, setPipelineStatus] = useState<PipelineStatus | null>(null);
  const [chunkFilter, setChunkFilter] = useState("");
  const [statusMessage, setStatusMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");

  async function refreshDocuments() {
    const records = await listDocuments(knowledgeBaseId);
    setDocuments(records);
  }

  async function refreshTasks() {
    const [nextTasks, nextPipelineStatus] = await Promise.all([
      listTasks(knowledgeBaseId),
      getPipelineStatus(knowledgeBaseId),
    ]);
    setTasks(nextTasks);
    setPipelineStatus(nextPipelineStatus);
  }

  async function handleSelectDocument(documentId: string) {
    try {
      setErrorMessage("");
      const [document, nextChunks] = await Promise.all([
        getDocument(knowledgeBaseId, documentId),
        getDocumentChunks(knowledgeBaseId, documentId, chunkFilter),
      ]);
      setSelectedDocument(document);
      setChunks(nextChunks);
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "文档详情加载失败");
    }
  }

  async function handleUploadFile() {
    if (!selectedFile) {
      setErrorMessage("请选择要上传的文件");
      return;
    }
    try {
      setErrorMessage("");
      const result = await uploadFile(knowledgeBaseId, selectedFile, indexingMode);
      setStatusMessage(result.message || result.task_id || "文件已提交入库");
      await Promise.all([refreshDocuments(), refreshTasks()]);
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "文件入库失败");
    }
  }

  async function handleInsertTexts() {
    if (!textContent.trim()) {
      setErrorMessage("请输入要入库的文本");
      return;
    }
    try {
      setErrorMessage("");
      const result = await insertTexts(knowledgeBaseId, textContent, sourceName || "manual.txt");
      setStatusMessage(result.message || result.task_id || "文本已提交入库");
      setTextContent("");
      await Promise.all([refreshDocuments(), refreshTasks()]);
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "文本入库失败");
    }
  }

  useEffect(() => {
    refreshDocuments().catch((error) => setErrorMessage(error instanceof Error ? error.message : "文档列表加载失败"));
    refreshTasks().catch(() => undefined);
  }, [knowledgeBaseId]);

  const latestTask = tasks[0] || null;
  const latestTaskStatus = latestTask?.status || pipelineStatus?.status || null;
  const latestTaskIsActive =
    Boolean(pipelineStatus?.busy) ||
    latestTaskStatus === "submitted" ||
    latestTaskStatus === "processing" ||
    latestTaskStatus === "running";

  return (
    <section className="page">
      <header className="page-header">
        <span>LightRAG 编排</span>
        <h1>入库索引</h1>
        <p>上传文件或提交文本，选择 quick / full 模式，观察 LightRAG pipeline 和任务状态。</p>
      </header>

      <div className="panel-grid">
        <article>
          <strong>文件入库</strong>
          <label className="field">
            <span>选择文件</span>
            <input type="file" onChange={(event) => setSelectedFile(event.target.files?.[0] || null)} />
          </label>
          <label className="field">
            <span>索引模式</span>
            <select value={indexingMode} onChange={(event) => setIndexingMode(event.target.value as "quick" | "full")}>
              <option value="quick">quick</option>
              <option value="full">full</option>
            </select>
          </label>
          <button type="button" onClick={handleUploadFile}>
            上传并入库
          </button>
        </article>

        <article>
          <strong>文本入库</strong>
          <label className="field">
            <span>来源文件名</span>
            <input value={sourceName} onChange={(event) => setSourceName(event.target.value)} />
          </label>
          <label className="field">
            <span>文本内容</span>
            <textarea value={textContent} onChange={(event) => setTextContent(event.target.value)} />
          </label>
          <button type="button" onClick={handleInsertTexts}>
            提交文本
          </button>
        </article>

        <article>
          <strong>任务状态</strong>
          <TaskTimeline
            status={latestTaskStatus}
            pipelineBusy={Boolean(pipelineStatus?.busy)}
            hasActiveTask={latestTaskIsActive}
          />
          <p>索引通常需要数十秒到数分钟，请保持页面打开。</p>
          {statusMessage ? <p>{statusMessage}</p> : null}
          {errorMessage ? <p className="error-text">{errorMessage}</p> : null}
        </article>
      </div>

      <section className="split-panel">
        <article>
          <h2>文档列表</h2>
          <button type="button" onClick={refreshDocuments}>
            刷新文档
          </button>
          <ul className="compact-list">
            {documents.map((document) => (
              <li key={document.id}>
                <button type="button" onClick={() => handleSelectDocument(document.id)}>
                  {document.title || document.source_name || document.id}
                </button>
                <span className="status-badge">{formatStatusLabel(document.status)}</span>
              </li>
            ))}
          </ul>
        </article>

        <article>
          <label className="field">
            <span>chunk 筛选</span>
            <input value={chunkFilter} onChange={(event) => setChunkFilter(event.target.value)} />
          </label>
          {selectedDocument ? (
            <button type="button" onClick={() => handleSelectDocument(selectedDocument.id)}>
              筛选 chunk
            </button>
          ) : null}
          <DocumentDetailPanel document={selectedDocument} chunks={chunks} />
        </article>
      </section>
    </section>
  );
}
