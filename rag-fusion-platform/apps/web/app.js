const API_BASE = localStorage.getItem("ragFusionApiBase") || "http://127.0.0.1:8081";

const elements = {
  serviceStatus: document.querySelector("#serviceStatus"),
  homeStatusSummary: document.querySelector("#homeStatusSummary"),
  refreshStatusButton: document.querySelector("#refreshStatusButton"),
  pipelineBadge: document.querySelector("#pipelineBadge"),
  knowledgeBaseSelect: document.querySelector("#knowledgeBaseSelect"),
  knowledgeBaseInput: document.querySelector("#knowledgeBaseInput"),
  createKnowledgeBaseButton: document.querySelector("#createKnowledgeBaseButton"),
  fileInput: document.querySelector("#fileInput"),
  indexingModeSelect: document.querySelector("#indexingModeSelect"),
  uploadFileButton: document.querySelector("#uploadFileButton"),
  sourceInput: document.querySelector("#sourceInput"),
  textInput: document.querySelector("#textInput"),
  submitTextButton: document.querySelector("#submitTextButton"),
  pollTaskButton: document.querySelector("#pollTaskButton"),
  recoverTasksButton: document.querySelector("#recoverTasksButton"),
  taskIdText: document.querySelector("#taskIdText"),
  taskStatusText: document.querySelector("#taskStatusText"),
  taskElapsedText: document.querySelector("#taskElapsedText"),
  taskStageText: document.querySelector("#taskStageText"),
  pipelineOutput: document.querySelector("#pipelineOutput"),
  queryModeSelect: document.querySelector("#queryModeSelect"),
  questionInput: document.querySelector("#questionInput"),
  queryButton: document.querySelector("#queryButton"),
  answerOutput: document.querySelector("#answerOutput"),
  citationsOutput: document.querySelector("#citationsOutput"),
  documentsOutput: document.querySelector("#documentsOutput"),
  documentDetailOutput: document.querySelector("#documentDetailOutput"),
  chunkQualityOutput: document.querySelector("#chunkQualityOutput"),
  chunkSearchInput: document.querySelector("#chunkSearchInput"),
  documentChunksOutput: document.querySelector("#documentChunksOutput"),
  queryDebugOutput: document.querySelector("#queryDebugOutput"),
  capabilitiesOutput: document.querySelector("#capabilitiesOutput"),
  tasksOutput: document.querySelector("#tasksOutput"),
  queriesOutput: document.querySelector("#queriesOutput"),
  viewTriggers: document.querySelectorAll("[data-view]"),
  views: {
    home: document.querySelector("#homeView"),
    "knowledge-base": document.querySelector("#knowledgeBaseView"),
    "document-parsing": document.querySelector("#documentParsingView"),
    indexing: document.querySelector("#indexingView"),
    query: document.querySelector("#queryView"),
    debug: document.querySelector("#debugView"),
    settings: document.querySelector("#settingsView"),
  },
};

const state = {
  taskId: "",
  pollTimer: null,
  startedAt: null,
  elapsedTimer: null,
  selectedDocumentId: "",
  activeView: "home",
};

const statusLabels = {
  idle: "空闲",
  busy: "处理中",
  offline: "离线",
  submitted: "已提交",
  queued: "排队中",
  pending: "等待中",
  processing: "处理中",
  processed: "已处理",
  completed: "已完成",
  failed: "失败",
  ingestion: "入库处理",
  ingestion_full: "完整入库",
  ingestion_quick: "快速入库",
  hybrid: "混合检索",
  graph: "图谱检索",
  vector: "向量检索",
};

function defaultSourceName() {
  const stamp = new Date().toISOString().replace(/[-:T.Z]/g, "").slice(0, 14);
  return `web/rag-fusion-web-${stamp}.txt`;
}

function setBusy(button, busy) {
  button.disabled = busy;
}

function setPipelineBadge(text, kind = "") {
  elements.pipelineBadge.textContent = label(text);
  elements.pipelineBadge.className = `badge ${kind}`.trim();
}

function label(value) {
  return statusLabels[String(value || "").toLowerCase()] || value || "-";
}

function switchView(viewName) {
  const nextView = elements.views[viewName] ? viewName : "home";
  state.activeView = nextView;

  for (const [name, view] of Object.entries(elements.views)) {
    view.setAttribute("data-active", String(name === nextView));
  }

  for (const trigger of elements.viewTriggers) {
    trigger.setAttribute("data-active", String(trigger.dataset.view === nextView));
  }
}

function updateHomeStatusSummary(pipeline = null) {
  const serviceText = elements.serviceStatus.textContent || "-";
  const taskStatus = elements.taskStatusText.textContent || "-";
  const stage = elements.taskStageText.textContent || "-";
  const pipelineText = pipeline ? (pipeline.busy ? "索引服务处理中" : "索引服务空闲") : "索引服务状态待刷新";
  elements.homeStatusSummary.textContent = `${serviceText} | ${pipelineText} | 当前任务 ${taskStatus} | 阶段 ${stage}`;
}

function formatElapsed(elapsedMilliseconds) {
  const totalSeconds = Math.max(0, Math.floor(elapsedMilliseconds / 1000));
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = String(totalSeconds % 60).padStart(2, "0");
  return `${minutes}:${seconds}`;
}

function updateElapsed() {
  if (state.startedAt === null) return;
  elements.taskElapsedText.textContent = formatElapsed(Date.now() - state.startedAt);
}

function setTaskStage(status, pipelineBusy = false) {
  const normalized = String(status || "").toLowerCase();
  if (/processed|completed/.test(normalized)) {
    elements.taskStageText.textContent = "已完成";
  } else if (normalized === "failed") {
    elements.taskStageText.textContent = "处理失败";
  } else if (pipelineBusy || normalized === "processing") {
    elements.taskStageText.textContent = "索引处理中";
  } else {
    elements.taskStageText.textContent = "等待处理";
  }
}

function startElapsedTimer() {
  stopElapsedTimer();
  state.startedAt = Date.now();
  updateElapsed();
  state.elapsedTimer = window.setInterval(updateElapsed, 1000);
}

function stopElapsedTimer() {
  if (state.elapsedTimer) {
    window.clearInterval(state.elapsedTimer);
    state.elapsedTimer = null;
  }
}

function writeLog(value) {
  elements.pipelineOutput.textContent =
    typeof value === "string" ? value : JSON.stringify(value, null, 2);
}

function currentKnowledgeBaseId() {
  return elements.knowledgeBaseInput.value.trim() || elements.knowledgeBaseSelect.value || "poc-kb";
}

async function requestJson(path, options = {}) {
  const headers = {...(options.headers || {})};
  if (!(options.body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
  }
  const response = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  const text = await response.text();
  const data = text ? JSON.parse(text) : null;

  if (!response.ok) {
    const detail = data?.detail || response.statusText;
    throw new Error(detail);
  }

  return data;
}

function renderCompactList(container, items, emptyText, renderItem) {
  container.textContent = "";

  if (!items.length) {
    const empty = document.createElement("div");
    empty.className = "compactItem";
    empty.textContent = emptyText;
    container.appendChild(empty);
    return;
  }

  for (const item of items) {
    const row = document.createElement("div");
    row.className = "compactItem";
    renderItem(row, item);
    container.appendChild(row);
  }
}

function resetDocumentDetail() {
  state.selectedDocumentId = "";
  elements.documentDetailOutput.textContent = "选择一个文档查看详情。";
  elements.chunkQualityOutput.textContent = "暂无 chunk 质量摘要。";
  elements.documentChunksOutput.textContent = "";
}

function appendCompactItem(row, titleText, detailText) {
  const title = document.createElement("strong");
  title.textContent = titleText;
  row.appendChild(title);

  const detail = document.createElement("span");
  detail.textContent = detailText;
  row.appendChild(detail);
}

function renderKnowledgeBaseOptions(knowledgeBases) {
  const selected = currentKnowledgeBaseId();
  elements.knowledgeBaseSelect.textContent = "";

  const ids = knowledgeBases.map((item) => item.id);
  const optionIds = ids.includes(selected) ? ids : [selected, ...ids];

  for (const id of optionIds) {
    const option = document.createElement("option");
    option.value = id;
    option.textContent = id;
    elements.knowledgeBaseSelect.appendChild(option);
  }

  elements.knowledgeBaseSelect.value = selected;
  elements.knowledgeBaseInput.value = selected;
}

async function loadKnowledgeBases() {
  const knowledgeBases = await requestJson("/v1/knowledge-bases");
  renderKnowledgeBaseOptions(knowledgeBases || []);
}

async function createKnowledgeBase() {
  const knowledgeBaseId = currentKnowledgeBaseId();

  if (!knowledgeBaseId) {
    writeLog("请先填写知识库名称。");
    return;
  }

  setBusy(elements.createKnowledgeBaseButton, true);
  try {
    const result = await requestJson("/v1/knowledge-bases", {
      method: "POST",
      body: JSON.stringify({
        id: knowledgeBaseId,
        name: knowledgeBaseId,
        description: "",
      }),
    });
    writeLog(result);
    await loadKnowledgeBases();
    await refreshProductState();
  } catch (error) {
    writeLog(error.message);
  } finally {
    setBusy(elements.createKnowledgeBaseButton, false);
  }
}

function capabilityValue(source, keys, fallback = "") {
  for (const key of keys) {
    if (source && source[key] !== undefined && source[key] !== null) {
      return source[key];
    }
  }
  return fallback;
}

function normalizeCapability(data, key, labelText) {
  const source = data?.[key] || data?.[labelText] || {};
  return {
    name: labelText,
    status: capabilityValue(source, ["status", "state", "available"], "unknown"),
    detail: capabilityValue(source, ["message", "detail", "version", "endpoint"], "等待后端能力信息"),
  };
}

function renderCapabilities(data, errorMessage = "") {
  elements.capabilitiesOutput.textContent = "";

  if (!data) {
    const empty = document.createElement("div");
    empty.className = "capabilityItem warn";
    empty.innerHTML = "<strong>能力接口暂未就绪</strong><span></span>";
    empty.querySelector("span").textContent = errorMessage || "后端 GET /v1/capabilities 尚未返回可用数据。";
    elements.capabilitiesOutput.appendChild(empty);
    return;
  }

  const capabilities = [
    normalizeCapability(data, "lightrag", "LightRAG"),
    normalizeCapability(data, "rag_anything", "RAG-Anything"),
    normalizeCapability(data, "product_api", "Product API"),
  ];

  for (const capability of capabilities) {
    const item = document.createElement("div");
    item.className = "capabilityItem";
    const title = document.createElement("strong");
    title.textContent = capability.name;
    const detail = document.createElement("span");
    detail.textContent = `${label(capability.status)} | ${capability.detail}`;
    item.appendChild(title);
    item.appendChild(detail);
    elements.capabilitiesOutput.appendChild(item);
  }
}

async function loadCapabilities() {
  try {
    const capabilities = await requestJson("/v1/capabilities");
    renderCapabilities(capabilities);
  } catch (error) {
    renderCapabilities(null, error.message);
  }
}

async function refreshProductState() {
  const knowledgeBaseId = currentKnowledgeBaseId();
  const encodedKnowledgeBaseId = encodeURIComponent(knowledgeBaseId);

  try {
    const [documents, tasks, queries] = await Promise.all([
      requestJson(`/v1/knowledge-bases/${encodedKnowledgeBaseId}/documents`),
      requestJson(`/v1/knowledge-bases/${encodedKnowledgeBaseId}/tasks`),
      requestJson(`/v1/knowledge-bases/${encodedKnowledgeBaseId}/queries`),
    ]);

    renderCompactList(elements.documentsOutput, documents || [], "还没有入库文档。", (row, documentRecord) => {
      appendCompactItem(
        row,
        documentRecord.title || documentRecord.id,
        `${label(documentRecord.status)} | 片段 ${documentRecord.chunk_count || 0} | ${documentRecord.source_file || "-"}`
      );
      const button = document.createElement("button");
      button.type = "button";
      button.className = "inlineAction";
      button.textContent = "查看";
      button.addEventListener("click", () => loadDocumentDetail(documentRecord.id));
      row.appendChild(button);
    });

    renderCompactList(elements.tasksOutput, tasks || [], "还没有处理任务。", (row, taskRecord) => {
      appendCompactItem(
        row,
        taskRecord.task_id,
        `${label(taskRecord.status)} | ${label(taskRecord.stage)} | ${taskRecord.document_id || "-"}`
      );
    });

    renderCompactList(elements.queriesOutput, queries || [], "还没有提问记录。", (row, queryRecord) => {
      appendCompactItem(
        row,
        queryRecord.question,
        `${label(queryRecord.mode)} | 引用 ${queryRecord.citation_count} 条`
      );
    });
  } catch (error) {
    renderCompactList(elements.documentsOutput, [], "暂时无法读取产品状态。", () => {});
    renderCompactList(elements.tasksOutput, [], "暂时无法读取产品状态。", () => {});
    renderCompactList(elements.queriesOutput, [], "暂时无法读取产品状态。", () => {});
    writeLog(error.message);
  }
}


async function loadDocumentDetail(documentId) {
  const knowledgeBaseId = currentKnowledgeBaseId();
  const encodedKnowledgeBaseId = encodeURIComponent(knowledgeBaseId);
  state.selectedDocumentId = documentId;
  elements.documentDetailOutput.textContent = "正在读取文档详情...";
  elements.documentChunksOutput.textContent = "";
  const query = elements.chunkSearchInput.value.trim();
  const [documentRecord, chunks] = await Promise.all([
    requestJson(`/v1/knowledge-bases/${encodedKnowledgeBaseId}/documents/${encodeURIComponent(documentId)}`),
    requestJson(
      `/v1/knowledge-bases/${encodedKnowledgeBaseId}/documents/${encodeURIComponent(documentId)}/chunks?q=${encodeURIComponent(query)}&limit=20&offset=0`
    ),
  ]);
  renderDocumentDetail(documentRecord);
  renderDocumentChunks(chunks || []);
}

function renderDocumentDetail(documentRecord) {
  elements.documentDetailOutput.textContent = "";
  const summary = document.createElement("div");
  summary.className = "detailGrid";
  const fields = [
    ["文件名", documentRecord.title],
    ["状态", label(documentRecord.status)],
    ["大小", `${documentRecord.file_size || 0} 字节`],
    ["类型", documentRecord.mime_type || "-"],
    ["片段数", documentRecord.chunk_count || 0],
    ["最近任务", documentRecord.latest_task_id || "-"],
    ["失败原因", documentRecord.last_error || "-"],
  ];
  for (const [name, value] of fields) {
    const item = document.createElement("div");
    const labelText = document.createElement("span");
    labelText.textContent = name;
    const strong = document.createElement("strong");
    strong.textContent = String(value);
    item.appendChild(labelText);
    item.appendChild(strong);
    summary.appendChild(item);
  }
  elements.documentDetailOutput.appendChild(summary);
  renderChunkQuality(documentRecord.chunk_quality);
}

function renderChunkQuality(chunk_quality) {
  elements.chunkQualityOutput.textContent = "";

  if (!chunk_quality) {
    elements.chunkQualityOutput.textContent = "暂无 chunk 质量摘要。";
    return;
  }

  const grid = document.createElement("div");
  grid.className = "qualityGrid";
  const fields = [
    ["chunk 总数", chunk_quality.total_chunks],
    ["平均字数", chunk_quality.average_chars],
    ["最短", chunk_quality.min_chars],
    ["最长", chunk_quality.max_chars],
    ["过短", chunk_quality.short_chunks],
    ["过长", chunk_quality.long_chunks],
    ["疑似乱码", chunk_quality.possible_garbled_chunks],
    ["疑似噪声", chunk_quality.possible_noise_chunks],
  ];

  for (const [name, value] of fields) {
    const item = document.createElement("div");
    const labelText = document.createElement("span");
    labelText.textContent = name;
    const strong = document.createElement("strong");
    strong.textContent = String(value ?? "-");
    item.appendChild(labelText);
    item.appendChild(strong);
    grid.appendChild(item);
  }

  elements.chunkQualityOutput.appendChild(grid);
  const warnings = chunk_quality.warnings || [];
  if (warnings.length) {
    const warningList = document.createElement("p");
    warningList.className = "qualityWarnings";
    warningList.textContent = `质量提示：${warnings.join("；")}`;
    elements.chunkQualityOutput.appendChild(warningList);
  }
}

function renderDocumentChunks(chunks) {
  elements.documentChunksOutput.textContent = "";
  if (!chunks.length) {
    elements.documentChunksOutput.textContent = "暂无可预览片段。";
    return;
  }
  for (const chunk of chunks) {
    const item = document.createElement("article");
    item.className = "chunkItem";
    const heading = document.createElement("strong");
    heading.textContent = `片段 ${chunk.chunk_index + 1} | ${chunk.char_count} 字`;
    const source = document.createElement("span");
    source.className = "chunkSource";
    source.textContent = `来源: ${chunk.source_name || "-"}`;
    const flags = document.createElement("div");
    flags.className = "qualityFlags";
    const quality_flags = chunk.quality_flags || [];
    if (quality_flags.length) {
      for (const flag of quality_flags) {
        const badge = document.createElement("span");
        badge.className = "qualityFlag";
        badge.textContent = flag;
        flags.appendChild(badge);
      }
    } else {
      const badge = document.createElement("span");
      badge.className = "qualityFlag ok";
      badge.textContent = "质量正常";
      flags.appendChild(badge);
    }
    const body = document.createElement("p");
    body.textContent = chunk.content;
    item.appendChild(heading);
    item.appendChild(source);
    item.appendChild(flags);
    item.appendChild(body);
    elements.documentChunksOutput.appendChild(item);
  }
}

function renderQueryDebug(debug) {
  elements.queryDebugOutput.textContent = "";

  if (!debug) {
    elements.queryDebugOutput.textContent = "本次查询未返回诊断信息。";
    return;
  }

  const grid = document.createElement("div");
  grid.className = "debugGrid";
  const fields = [
    ["问题", debug.question || "-"],
    ["模式", label(debug.mode)],
    ["Top K", debug.top_k],
    ["有回答", debug.answer_present ? "是" : "否"],
    ["引用数", debug.citation_count],
    ["含 snippet 引用", debug.citations_with_snippet],
  ];

  for (const [name, value] of fields) {
    const item = document.createElement("div");
    const labelText = document.createElement("span");
    labelText.textContent = name;
    const strong = document.createElement("strong");
    strong.textContent = String(value ?? "-");
    item.appendChild(labelText);
    item.appendChild(strong);
    grid.appendChild(item);
  }

  elements.queryDebugOutput.appendChild(grid);
  const warnings = debug.warnings || [];
  if (warnings.length) {
    const warningList = document.createElement("p");
    warningList.className = "qualityWarnings";
    warningList.textContent = `诊断提示：${warnings.join("；")}`;
    elements.queryDebugOutput.appendChild(warningList);
  }
  if (debug.raw_summary) {
    const raw = document.createElement("pre");
    raw.className = "rawSummary";
    raw.textContent =
      typeof debug.raw_summary === "string" ? debug.raw_summary : JSON.stringify(debug.raw_summary, null, 2);
    elements.queryDebugOutput.appendChild(raw);
  }
}
async function refreshStatus() {
  const encodedKnowledgeBaseId = encodeURIComponent(currentKnowledgeBaseId());
  try {
    const [health, pipeline] = await Promise.all([
      requestJson("/health"),
      requestJson(`/v1/knowledge-bases/${encodedKnowledgeBaseId}/pipeline-status`),
    ]);
    elements.serviceStatus.textContent = `${health.app} 已连接：${API_BASE}`;
    setPipelineBadge(pipeline.busy ? "busy" : "idle", pipeline.busy ? "warn" : "ok");
    updateHomeStatusSummary(pipeline);
    writeLog({
      服务状态: pipeline.busy ? "处理中" : "空闲",
      最新消息: pipeline.latest_message,
      文档数: pipeline.docs,
      批次: `${pipeline.current_batch}/${pipeline.total_batches}`,
    });
    await refreshProductState();
  } catch (error) {
    elements.serviceStatus.textContent = `API 未连接：${API_BASE}`;
    setPipelineBadge("offline", "warn");
    updateHomeStatusSummary();
    writeLog(error.message);
  }
}

async function submitText() {
  const knowledgeBaseId = currentKnowledgeBaseId();
  const source = elements.sourceInput.value.trim() || defaultSourceName();
  const text = elements.textInput.value.trim();

  if (!text) {
    writeLog("请先填写要写入知识库的文本。");
    return;
  }

  setBusy(elements.submitTextButton, true);
  try {
    const result = await requestJson(`/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/documents/texts`, {
      method: "POST",
      body: JSON.stringify({
        texts: [text],
        file_sources: [source],
      }),
    });

    state.taskId = result.task_id;
    elements.sourceInput.value = source;
    elements.taskIdText.textContent = state.taskId;
    elements.taskStatusText.textContent = "已提交";
    setTaskStage("submitted");
    startElapsedTimer();
    writeLog(result);
    await loadKnowledgeBases();
    await refreshProductState();
    startPollingTask();
  } catch (error) {
    elements.taskStatusText.textContent = "失败";
    writeLog(error.message);
  } finally {
    setBusy(elements.submitTextButton, false);
  }
}

async function uploadSelectedFile() {
  const knowledgeBaseId = currentKnowledgeBaseId();
  const file = elements.fileInput.files?.[0];
  if (!file) {
    writeLog("请先选择要上传的文件。");
    return;
  }

  const formData = new FormData();
  formData.append("file", file);
  formData.append("indexing_mode", elements.indexingModeSelect.value);
  setBusy(elements.uploadFileButton, true);

  try {
    const result = await requestJson(
      `/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/documents/files`,
      {method: "POST", body: formData}
    );
    state.taskId = result.task_id;
    elements.taskIdText.textContent = state.taskId;
    elements.taskStatusText.textContent = "已提交";
    setTaskStage("submitted");
    startElapsedTimer();
    writeLog({上传文件: file.name, 入库模式: label(`ingestion_${elements.indexingModeSelect.value}`), ...result});
    await loadKnowledgeBases();
    await refreshProductState();
    startPollingTask();
  } catch (error) {
    elements.taskStatusText.textContent = "失败";
    setTaskStage("failed");
    writeLog(error.message);
  } finally {
    setBusy(elements.uploadFileButton, false);
  }
}

async function recoverAbnormalTasks() {
  const encodedKnowledgeBaseId = encodeURIComponent(currentKnowledgeBaseId());
  setBusy(elements.recoverTasksButton, true);
  try {
    const result = await requestJson(`/v1/knowledge-bases/${encodedKnowledgeBaseId}/tasks/recover`, {method: "POST"});
    elements.taskStatusText.textContent = "恢复已启动";
    writeLog({恢复任务: result.message || result.status});
    if (state.taskId) startPollingTask();
    await refreshProductState();
  } catch (error) {
    writeLog(error.message);
  } finally {
    setBusy(elements.recoverTasksButton, false);
  }
}

async function pollTaskOnce() {
  if (!state.taskId) {
    writeLog("还没有提交任务。请先点击“提交到知识库”。");
    return;
  }

  const encodedKnowledgeBaseId = encodeURIComponent(currentKnowledgeBaseId());
  const [pipeline, task] = await Promise.all([
    requestJson(`/v1/knowledge-bases/${encodedKnowledgeBaseId}/pipeline-status`),
    requestJson(`/v1/knowledge-bases/${encodedKnowledgeBaseId}/tasks/${encodeURIComponent(state.taskId)}`),
  ]);

  elements.taskStatusText.textContent = label(task.status);
  setTaskStage(task.status, pipeline.busy);
  setPipelineBadge(pipeline.busy ? "busy" : "idle", pipeline.busy ? "warn" : "ok");
  writeLog({
    任务ID: state.taskId,
    任务状态: label(task.status),
    流水线状态: pipeline.busy ? "处理中" : "空闲",
    最新消息: pipeline.latest_message,
    文档: task.documents,
  });

  if (/processed|completed|failed/i.test(task.status)) {
    stopPollingTask();
    stopElapsedTimer();
  }

  await refreshProductState();
}

function startPollingTask() {
  stopPollingTask();
  state.pollTimer = window.setInterval(() => {
    pollTaskOnce().catch((error) => writeLog(error.message));
  }, 5000);
  pollTaskOnce().catch((error) => writeLog(error.message));
}

function stopPollingTask() {
  if (state.pollTimer) {
    window.clearInterval(state.pollTimer);
    state.pollTimer = null;
  }
}

async function runQuery() {
  const knowledgeBaseId = currentKnowledgeBaseId();
  const question = elements.questionInput.value.trim();

  if (!question) {
    elements.answerOutput.textContent = "请先填写问题。";
    elements.answerOutput.classList.add("errorText");
    return;
  }

  elements.answerOutput.classList.remove("errorText");
  elements.answerOutput.textContent = "正在查询...";
  elements.citationsOutput.textContent = "";
  setBusy(elements.queryButton, true);

  try {
    const result = await requestJson(`/v1/knowledge-bases/${encodeURIComponent(knowledgeBaseId)}/query`, {
      method: "POST",
      body: JSON.stringify({
        question,
        mode: elements.queryModeSelect.value,
        top_k: 5,
      }),
    });

    elements.answerOutput.textContent = result.answer || "没有返回回答。";
    renderCitations(result.citations || []);
    renderQueryDebug(result.debug);
    await refreshProductState();
  } catch (error) {
    elements.answerOutput.textContent = error.message;
    elements.answerOutput.classList.add("errorText");
  } finally {
    setBusy(elements.queryButton, false);
  }
}

function renderCitations(citations) {
  elements.citationsOutput.textContent = "";

  if (!citations.length) {
    elements.citationsOutput.textContent = "没有引用来源。";
    return;
  }

  for (const citation of citations) {
    const item = document.createElement("div");
    item.className = "citation";

    const title = document.createElement("strong");
    title.textContent = citation.title || citation.document_id || "未命名来源";
    item.appendChild(title);

    const meta = document.createElement("div");
    meta.className = "citationMeta";
    meta.textContent = [
      citation.document_id ? `文档: ${citation.document_id}` : "",
      citation.chunk_id ? `片段: ${citation.chunk_id}` : "",
      citation.score !== null && citation.score !== undefined ? `分数: ${citation.score}` : "",
    ].filter(Boolean).join(" | ");

    const snippet = document.createElement("p");
    snippet.className = "citationSnippet";
    snippet.textContent = citation.snippet || "该引用未返回可展示片段。";

    item.appendChild(meta);
    item.appendChild(snippet);

    elements.citationsOutput.appendChild(item);
  }
}

function initializeDefaults() {
  elements.knowledgeBaseInput.value = "poc-kb";
  elements.sourceInput.value = defaultSourceName();
  elements.textInput.value =
    "这是 RAG Fusion 控制台测试文本。它用于验证：前端提交文本，产品 API 接收请求，LightRAG 完成索引，然后用户可以通过问答检索到这段内容。";
  elements.questionInput.value = "这段 RAG Fusion 控制台测试文本验证了什么？";
}

async function initialize() {
  switchView(state.activeView);
  initializeDefaults();
  renderCapabilities(null, "正在等待能力接口返回。");
  try {
    await loadKnowledgeBases();
  } catch (error) {
    renderKnowledgeBaseOptions([]);
    writeLog(error.message);
  }
  await loadCapabilities();
  await refreshStatus();
}

for (const trigger of elements.viewTriggers) {
  trigger.addEventListener("click", () => switchView(trigger.dataset.view));
}

elements.refreshStatusButton.addEventListener("click", refreshStatus);
elements.knowledgeBaseSelect.addEventListener("change", () => {
  elements.knowledgeBaseInput.value = elements.knowledgeBaseSelect.value;
  resetDocumentDetail();
  refreshProductState().catch((error) => writeLog(error.message));
});
elements.createKnowledgeBaseButton.addEventListener("click", createKnowledgeBase);
elements.uploadFileButton.addEventListener("click", uploadSelectedFile);
elements.submitTextButton.addEventListener("click", submitText);
elements.pollTaskButton.addEventListener("click", () => pollTaskOnce().catch((error) => writeLog(error.message)));
elements.recoverTasksButton.addEventListener("click", recoverAbnormalTasks);
elements.chunkSearchInput.addEventListener("change", () => {
  if (state.selectedDocumentId) loadDocumentDetail(state.selectedDocumentId);
});
elements.queryButton.addEventListener("click", runQuery);

initialize().catch((error) => writeLog(error.message));
