import { useEffect, useState, type ReactNode } from "react";
import { useWorkbench } from "../app/providers";
import { DEFAULT_API_BASE } from "../api/client";
import { getCitationSource, type CitationSourceResponse, type DocumentAsset } from "../api/ingestion";
import { listKnowledgeBases, type KnowledgeBaseRecord } from "../api/knowledgeBases";
import {
  runQuery,
  type AnswerBullet,
  type AnswerReference,
  type AnswerSection,
  type EvidenceItem,
  type QueryOptions,
  type QueryResponse,
} from "../api/query";
import { CitationPanel } from "../components/query/CitationPanel";
import { readableSourceText } from "../utils/readableSourceText";

const DEFAULT_QUERY_OPTIONS: QueryOptions = {
  mode: "mix",
  top_k: 5,
  chunk_top_k: 20,
  enable_rerank: true,
  include_references: true,
  include_chunk_content: true,
  max_entity_tokens: 6000,
  max_relation_tokens: 8000,
  max_total_tokens: 30000,
};

const MIN_IMAGE_ZOOM = 0.5;
const MAX_IMAGE_ZOOM = 3;
const IMAGE_ZOOM_STEP = 0.25;

function formatEvidenceId(value: AnswerReference | undefined) {
  const raw = value === undefined || value === null ? "" : String(value).trim();
  if (/^E\d+$/i.test(raw)) return raw.toUpperCase();
  return raw;
}

function displayEvidenceId(evidence: EvidenceItem) {
  return formatEvidenceId(evidence.evidence_id);
}

function normalizeEvidencePack(result: QueryResponse): EvidenceItem[] {
  const items = result.evidence_pack?.length ? result.evidence_pack : result.citations || [];
  return items.map((evidence) => ({
    ...evidence,
    evidence_id: displayEvidenceId(evidence) || undefined,
  }));
}

function normalizeAnswerSections(result: QueryResponse): AnswerSection[] {
  if (result.answer_sections?.length) return result.answer_sections;
  if (!result.answer) return [];
  return [{ id: "answer", text: result.answer }];
}

function sectionText(section: AnswerSection) {
  return section.text || section.content || "";
}

function bulletText(bullet: string | AnswerBullet) {
  return typeof bullet === "string" ? bullet : bullet.text || bullet.content || "";
}

function evidenceReferences(section: AnswerSection, bullet?: string | AnswerBullet): AnswerReference[] {
  if (bullet && typeof bullet !== "string" && bullet.evidence_ids?.length) return bullet.evidence_ids;
  return section.evidence_ids || [];
}

function matchesEvidenceReference(evidence: EvidenceItem, reference: AnswerReference) {
  const referenceText = String(reference);
  const displayId = displayEvidenceId(evidence);
  const candidates = [
    displayId,
    evidence.evidence_id,
    evidence.reference_id,
  ];
  return candidates.some((candidate) => candidate && String(candidate) === referenceText);
}

function findEvidenceIndex(reference: AnswerReference, evidenceItems: EvidenceItem[]) {
  return evidenceItems.findIndex((evidence) => matchesEvidenceReference(evidence, reference));
}

function resolveEvidenceId(reference: AnswerReference, evidenceItems: EvidenceItem[]) {
  return matchingEvidenceIds(reference, evidenceItems)[0] || "";
}

function displayEvidenceLabel(reference: AnswerReference, evidenceItems: EvidenceItem[]) {
  const index = findEvidenceIndex(reference, evidenceItems);
  return index >= 0 ? displayEvidenceId(evidenceItems[index]) : formatEvidenceId(reference);
}

function uniqueEvidenceIds(evidenceItems: EvidenceItem[]) {
  return Array.from(new Set(evidenceItems.map(displayEvidenceId).filter(Boolean)));
}

function matchingEvidenceIds(reference: AnswerReference, evidenceItems: EvidenceItem[]) {
  const normalizedReference = formatEvidenceId(reference);
  const directMatches = evidenceItems.filter((evidence) => displayEvidenceId(evidence) === normalizedReference);
  if (directMatches.length) return uniqueEvidenceIds(directMatches);
  return uniqueEvidenceIds(evidenceItems.filter((evidence) => matchesEvidenceReference(evidence, reference)));
}

function sourceCitationId(evidence: EvidenceItem | undefined) {
  return evidence?.citation_id || evidence?.id || evidence?.evidence_id || "";
}

function sourceText(value?: string | null) {
  return (value || "").trim();
}

function sourceAssetTypeLabel(assetType?: string) {
  if (assetType === "table") return "表格";
  if (assetType === "image" || assetType === "drawing") return "图片/绘图";
  if (assetType === "equation") return "公式";
  return "解析资产";
}

function sourceAssetPageLabel(asset: DocumentAsset) {
  return asset.page_idx !== null && asset.page_idx !== undefined ? `第 ${asset.page_idx + 1} 页` : "页码未返回";
}

function sourceAssetTableRows(asset: DocumentAsset) {
  return asset.table_json?.rows || asset.table?.rows || [];
}

function sourceAssetCaption(asset: DocumentAsset) {
  return readableSourceText(asset.caption);
}

function sourceAssetTableFallback(asset: DocumentAsset) {
  const table = asset.table_json || asset.table || {};
  for (const key of ["table_body", "html", "content", "text"] as const) {
    const value = table[key];
    if (typeof value === "string" && value.trim()) return readableSourceText(value);
  }
  return "";
}

function sourceAssetPreviewUrl(url?: string | null) {
  if (!url) return "";
  if (/^https?:\/\//i.test(url)) return url;
  return `${DEFAULT_API_BASE}${url.startsWith("/") ? url : `/${url}`}`;
}

function sourceAssetPreviewTitle(asset: DocumentAsset) {
  return sourceAssetCaption(asset) || sourceAssetTypeLabel(asset.asset_type);
}

function clampImageZoom(value: number) {
  return Math.min(MAX_IMAGE_ZOOM, Math.max(MIN_IMAGE_ZOOM, value));
}

function sourceTableMinWidth(rows: ReturnType<typeof sourceAssetTableRows>) {
  const columnCount = Math.max(...rows.map((row) => row.length), 1);
  return `${Math.max(columnCount * 420, 1280)}px`;
}

function renderSourceAsset(asset: DocumentAsset, openImagePreview: (image: { url: string; title: string }) => void) {
  const rows = sourceAssetTableRows(asset);
  const caption = sourceAssetCaption(asset);
  const tableFallback = sourceAssetTableFallback(asset);
  const previewUrl = sourceAssetPreviewUrl(asset.preview_url);
  const previewTitle = sourceAssetPreviewTitle(asset);
  return (
    <article className={`source-asset-card${asset.asset_type === "table" ? " is-table" : ""}`} key={asset.id}>
      <header>
        <strong>{sourceAssetTypeLabel(asset.asset_type)}</strong>
        <span>{sourceAssetPageLabel(asset)}</span>
      </header>
      {previewUrl ? (
        <button
          type="button"
          className="source-asset-preview-button"
          onClick={() => openImagePreview({ url: previewUrl, title: previewTitle })}
          aria-label={`查看大图：${previewTitle}`}
        >
          <img className="source-asset-preview" src={previewUrl} alt={previewTitle} loading="lazy" />
        </button>
      ) : null}
      {caption ? <p className="source-asset-caption">{caption}</p> : null}
      {asset.ocr_text && asset.asset_type !== "table" ? <p>{asset.ocr_text}</p> : null}
      {rows.length ? (
        <div className="source-asset-table-wrap">
          <table className="readable-table" style={{ minWidth: sourceTableMinWidth(rows), tableLayout: "fixed" }}>
            <thead>
              <tr>
                {rows[0].map((cell, cellIndex) => (
                  <th scope="col" key={`${asset.id}-head-${cellIndex}`}>
                    {readableSourceText(cell.text || "")}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.slice(1).map((row, rowIndex) => (
                <tr key={`${asset.id}-row-${rowIndex}`}>
                  {row.map((cell, cellIndex) => (
                    <td key={`${asset.id}-cell-${rowIndex}-${cellIndex}`}>{readableSourceText(cell.text || "")}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
      {!rows.length && tableFallback ? <p className="source-asset-table-fallback">{tableFallback}</p> : null}
    </article>
  );
}

function formatEvidencePageRange(evidence?: CitationSourceResponse["evidence"]) {
  const start = evidence?.page_start;
  const end = evidence?.page_end;
  if (start === null || start === undefined) return "原文页码未返回";
  if (end === null || end === undefined || end === start) return `第 ${start + 1} 页`;
  return `第 ${start + 1}-${end + 1} 页`;
}

function SourceVerificationDialog({
  source,
  isLoading,
  errorMessage,
  onClose,
}: {
  source: CitationSourceResponse | null;
  isLoading: boolean;
  errorMessage: string;
  onClose: () => void;
}) {
  const evidence = source?.evidence;
  const passages = evidence?.text_passages || [];
  const directPassages = passages.filter((passage) => passage.is_direct);
  const primaryPassages = directPassages.length ? directPassages : passages.slice(0, 1);
  const hasAssets = Boolean(source?.assets?.length);
  const [previewImage, setPreviewImage] = useState<{ url: string; title: string } | null>(null);
  const [previewImageZoom, setPreviewImageZoom] = useState(1);

  useEffect(() => {
    if (!previewImage) return undefined;
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setPreviewImage(null);
      } else if (event.key === "+" || event.key === "=") {
        event.preventDefault();
        setPreviewImageZoom((value) => clampImageZoom(value + IMAGE_ZOOM_STEP));
      } else if (event.key === "-") {
        event.preventDefault();
        setPreviewImageZoom((value) => clampImageZoom(value - IMAGE_ZOOM_STEP));
      } else if (event.key === "0") {
        event.preventDefault();
        setPreviewImageZoom(1);
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [previewImage]);

  function openImagePreview(image: { url: string; title: string }) {
    setPreviewImageZoom(1);
    setPreviewImage(image);
  }

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <section className="source-verification-dialog" role="dialog" aria-modal="true" onClick={(event) => event.stopPropagation()}>
        <header className="source-verification-header">
          <div>
            <span>来源核验</span>
            <h2>{source?.evidence_id ? `证据 ${source.evidence_id}` : "证据来源"}</h2>
            {evidence?.document_title ? (
              <p className="source-verification-origin">
                {evidence.document_title} · {formatEvidencePageRange(evidence)}
              </p>
            ) : null}
          </div>
          <button type="button" className="secondary-action" onClick={onClose}>
            关闭
          </button>
        </header>
        {isLoading ? <p className="muted-text">正在加载来源...</p> : null}
        {errorMessage ? <p className="error-text">{errorMessage}</p> : null}
        {!isLoading && !errorMessage ? (
          <div className="source-verification-grid">
            <section className="verification-card verification-summary">
              <span className="verification-label">答案中的依据</span>
              <p className="verification-answer">
                {sourceText(evidence?.answer_text || source?.answer_text) || "当前答案没有可核验的来源句。"}
              </p>
            </section>
            <section className="verification-card verification-main">
              <span className="verification-label">来源资料</span>
              <h3>{evidence?.document_title || "原文资料"}</h3>
              {hasAssets ? (
                <div className="source-assets">{source?.assets?.map((asset) => renderSourceAsset(asset, openImagePreview))}</div>
              ) : primaryPassages.length ? (
                <div className="verification-source-list">
                  {primaryPassages.map((passage, index) => (
                    <div className="verification-source-block is-highlighted" key={`direct-${index}`}>
                      <small>{passage.page_idx !== null && passage.page_idx !== undefined ? `第 ${passage.page_idx + 1} 页` : "原文"}</small>
                      <p>{readableSourceText(passage.text) || "该来源暂无可展示文本。"}</p>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="muted-text">当前证据没有可展示的正文、表格或图片。</p>
              )}
            </section>
            {passages.length ? (
              <section className="verification-card verification-context">
                <span className="verification-label">原文上下文</span>
                <h3>相关段落</h3>
                <div className="verification-source-list">
                  {passages.map((passage, index) => (
                    <div
                      className={`verification-source-block${passage.is_direct ? " is-highlighted" : ""}`}
                      key={`passage-${index}`}
                    >
                      <small>{passage.page_idx !== null && passage.page_idx !== undefined ? `第 ${passage.page_idx + 1} 页` : "原文"}</small>
                      <p>{readableSourceText(passage.text) || "该位置暂无可展示文本。"}</p>
                    </div>
                  ))}
                </div>
              </section>
            ) : null}
          </div>
        ) : null}
        {previewImage ? (
          <div className="source-image-lightbox" role="dialog" aria-modal="true" onClick={() => setPreviewImage(null)}>
            <div className="source-image-lightbox-stage" onClick={(event) => event.stopPropagation()}>
              <header>
                <strong>{previewImage.title}</strong>
                <div className="source-image-lightbox-actions">
                  <button
                    type="button"
                    className="source-image-lightbox-control"
                    onClick={() => setPreviewImageZoom((value) => clampImageZoom(value - IMAGE_ZOOM_STEP))}
                    aria-label="缩小图片"
                  >
                    -
                  </button>
                  <span>{Math.round(previewImageZoom * 100)}%</span>
                  <button
                    type="button"
                    className="source-image-lightbox-control"
                    onClick={() => setPreviewImageZoom((value) => clampImageZoom(value + IMAGE_ZOOM_STEP))}
                    aria-label="放大图片"
                  >
                    +
                  </button>
                  <button type="button" className="source-image-lightbox-reset" onClick={() => setPreviewImageZoom(1)}>
                    重置
                  </button>
                  <button type="button" className="source-image-lightbox-close" onClick={() => setPreviewImage(null)}>
                    关闭
                  </button>
                </div>
              </header>
              <div className="source-image-lightbox-viewport">
                <img
                  src={previewImage.url}
                  alt={previewImage.title}
                  style={{ width: `${previewImageZoom * 100}%`, maxWidth: previewImageZoom <= 1 ? "100%" : "none" }}
                />
              </div>
            </div>
          </div>
        ) : null}
      </section>
    </div>
  );
}

export function QueryPage() {
  const { knowledgeBaseId, setKnowledgeBaseId } = useWorkbench();
  const [knowledgeBases, setKnowledgeBases] = useState<KnowledgeBaseRecord[]>([]);
  const [selectedKnowledgeBaseId, setSelectedKnowledgeBaseId] = useState(knowledgeBaseId);
  const [question, setQuestion] = useState("");
  const [answerSections, setAnswerSections] = useState<AnswerSection[]>([]);
  const [evidencePack, setEvidencePack] = useState<EvidenceItem[]>([]);
  const [selectedEvidenceId, setSelectedEvidenceId] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState("");
  const [sourceDetail, setSourceDetail] = useState<CitationSourceResponse | null>(null);
  const [isSourceOpen, setIsSourceOpen] = useState(false);
  const [isSourceLoading, setIsSourceLoading] = useState(false);
  const [sourceErrorMessage, setSourceErrorMessage] = useState("");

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

  function resetResult() {
    setAnswerSections([]);
    setEvidencePack([]);
    setSelectedEvidenceId("");
    setSourceDetail(null);
    setIsSourceOpen(false);
    setSourceErrorMessage("");
  }

  function handleSelectKnowledgeBase(value: string) {
    setSelectedKnowledgeBaseId(value);
    setKnowledgeBaseId(value);
    resetResult();
    setErrorMessage("");
  }

  async function handleSelectEvidence(reference: AnswerReference) {
    const nextEvidenceId = resolveEvidenceId(reference, evidencePack);
    if (!nextEvidenceId) return;
    setSelectedEvidenceId(nextEvidenceId);
    const index = evidencePack.findIndex((evidence) => displayEvidenceId(evidence) === nextEvidenceId);
    const citationId = sourceCitationId(evidencePack[index]);
    if (!citationId || !selectedKnowledgeBaseId) {
      setSourceDetail(null);
      setSourceErrorMessage("当前证据暂时无法定位到原文来源。");
      setIsSourceOpen(true);
      return;
    }
    try {
      setIsSourceOpen(true);
      setIsSourceLoading(true);
      setSourceErrorMessage("");
      const source = await getCitationSource(selectedKnowledgeBaseId, citationId);
      setSourceDetail(source);
    } catch {
      setSourceDetail(null);
      setSourceErrorMessage("来源加载失败，请稍后重试。");
    } finally {
      setIsSourceLoading(false);
    }
  }

  function renderEvidenceButton(reference: AnswerReference, key: string) {
    const resolvedId = resolveEvidenceId(reference, evidencePack);
    if (!resolvedId) return null;
    const selected = selectedEvidenceId === resolvedId;
    return (
      <button
        type="button"
        className={`answer-reference-button${selected ? " selected" : ""}`}
        key={key}
        onClick={() => void handleSelectEvidence(reference)}
        aria-pressed={selected}
      >
        [{displayEvidenceLabel(reference, evidencePack)}]
      </button>
    );
  }

  function renderEvidenceButtons(reference: AnswerReference, keyPrefix: string) {
    return matchingEvidenceIds(reference, evidencePack).map((resolvedId, index) =>
      renderEvidenceButton(resolvedId, `${keyPrefix}-${resolvedId}-${index}`)
    );
  }

  function renderEvidenceReferences(references: AnswerReference[]) {
    const linkedReferences = Array.from(
      new Set(references.flatMap((reference) => matchingEvidenceIds(reference, evidencePack)))
    );
    if (!linkedReferences.length) return <span className="no-evidence-label">未返回证据绑定</span>;
    return (
      <span className="answer-reference-row" aria-label="答案来源">
        {linkedReferences.map((reference) => renderEvidenceButton(reference, `tail-${reference}`))}
      </span>
    );
  }

  function renderAnswerTextWithEvidenceLinks(text: string, fallbackReferences: AnswerReference[], keyPrefix: string) {
    const parts = text.split(/(\[(?:E\d+|\^?\d+)\])/gi).filter((part) => part.length > 0);
    const rendered: ReactNode[] = [];
    let hasInlineReference = false;
    parts.forEach((part, index) => {
      const match = part.match(/^\[(E\d+|\^?\d+)\]$/i);
      if (match) {
        const marker = match[1].replace(/^\^/, "").toUpperCase();
        const buttons = renderEvidenceButtons(marker, `${keyPrefix}-evidence-${index}`);
        if (buttons.length) {
          hasInlineReference = true;
          rendered.push(...buttons);
          return;
        }
      }
      rendered.push(part);
    });
    if (!hasInlineReference) {
      rendered.push(renderEvidenceReferences(fallbackReferences));
    }
    return rendered;
  }

  function renderAnswerSection(section: AnswerSection, sectionIndex: number) {
    const paragraphs = section.paragraphs?.length ? section.paragraphs : sectionText(section) ? [sectionText(section)] : [];
    const title = section.title || section.heading;
    return (
      <section className="answer-section" key={section.id || `section-${sectionIndex}`}>
        {title ? <h3>{title}</h3> : null}
        {paragraphs.map((paragraph, index) => (
          <p key={`paragraph-${index}`}>
            {renderAnswerTextWithEvidenceLinks(paragraph, evidenceReferences(section), `section-${sectionIndex}-paragraph-${index}`)}
          </p>
        ))}
        {section.bullets?.length ? (
          <ul>
            {section.bullets.map((bullet, index) => (
              <li key={`bullet-${index}`}>
                {renderAnswerTextWithEvidenceLinks(
                  bulletText(bullet),
                  evidenceReferences(section, bullet),
                  `section-${sectionIndex}-bullet-${index}`
                )}
              </li>
            ))}
          </ul>
        ) : null}
      </section>
    );
  }

  async function handleRunQuery() {
    if (!question.trim()) {
      setErrorMessage("请输入要检索的问题");
      return;
    }
    if (!selectedKnowledgeBaseId) {
      setErrorMessage("请先选择知识库");
      return;
    }
    try {
      setIsLoading(true);
      setErrorMessage("");
      const result = await runQuery(selectedKnowledgeBaseId, question, DEFAULT_QUERY_OPTIONS);
      const nextEvidencePack = normalizeEvidencePack(result);
      setAnswerSections(normalizeAnswerSections(result));
      setEvidencePack(nextEvidencePack);
      setSelectedEvidenceId(nextEvidencePack[0] ? displayEvidenceId(nextEvidencePack[0]) : "");
      setSourceDetail(null);
      setIsSourceOpen(false);
      setSourceErrorMessage("");
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "检索失败");
    } finally {
      setIsLoading(false);
    }
  }

  return (
    <section className="page">
      <header className="page-header">
        <span>检索工作台</span>
        <h1>检索问答</h1>
        <p>围绕选定知识库提问，查看带证据编号的答案，并核验对应文档中的正文、表格或图片。</p>
      </header>

      <div className="query-workbench">
        <aside className="query-control-panel">
          <h2>提问</h2>
          <label className="field">
            <span>选择知识库</span>
            <select value={selectedKnowledgeBaseId} onChange={(event) => handleSelectKnowledgeBase(event.target.value)}>
              {!knowledgeBases.length ? <option value={selectedKnowledgeBaseId}>{selectedKnowledgeBaseId || "暂无知识库"}</option> : null}
              {knowledgeBases.map((item) => (
                <option value={item.id} key={item.id}>
                  {item.name || item.id}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>问题</span>
            <textarea value={question} onChange={(event) => setQuestion(event.target.value)} placeholder="请输入检索问题" />
          </label>
          <button type="button" className="primary-action" onClick={handleRunQuery} disabled={isLoading || !selectedKnowledgeBaseId}>
            {isLoading ? "检索中..." : "开始检索"}
          </button>
          {errorMessage ? <p className="error-text">{errorMessage}</p> : null}
        </aside>

        <main className="query-answer-panel">
          <div className="panel-title-row">
            <div>
              <span>答案</span>
              <h2>{answerSections.length ? "答案" : "等待提问"}</h2>
            </div>
          </div>
          <article className="answer-card">
            {answerSections.length ? (
              answerSections.map(renderAnswerSection)
            ) : (
              <p className="muted-text">提交问题后，这里展示带证据编号的答案。</p>
            )}
          </article>
        </main>

        <CitationPanel evidenceItems={evidencePack} selectedEvidenceId={selectedEvidenceId} onSelectEvidence={handleSelectEvidence} />
      </div>
      {isSourceOpen ? (
        <SourceVerificationDialog
          source={sourceDetail}
          isLoading={isSourceLoading}
          errorMessage={sourceErrorMessage}
          onClose={() => setIsSourceOpen(false)}
        />
      ) : null}
    </section>
  );
}
