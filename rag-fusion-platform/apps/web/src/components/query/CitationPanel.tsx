import { useMemo } from "react";
import type { AnswerReference, Citation, EvidenceItem } from "../../api/query";

function formatEvidenceId(value: AnswerReference | undefined) {
  const raw = value === undefined || value === null ? "" : String(value).trim();
  if (/^E\d+$/i.test(raw)) return raw.toUpperCase();
  return raw;
}

function displayEvidenceId(evidence: EvidenceItem) {
  return formatEvidenceId(evidence.evidence_id);
}

function citationKey(citation: Citation, index: number) {
  return citation.citation_id || citation.id || `citation-${index + 1}`;
}

function formatPageLabel(pageIdx?: number | null) {
  if (pageIdx === null || pageIdx === undefined) return "未返回页码";
  return `第 ${pageIdx + 1} 页`;
}

function sourceTypeLabel(evidence: EvidenceItem) {
  const assetType = String(evidence.asset_type || "").toLowerCase();
  if (assetType === "table") return "表格";
  if (assetType === "image" || assetType === "drawing") return "图片";
  if (assetType === "equation") return "公式";
  const sourceType = String(evidence.source_type || "").toLowerCase();
  const internalId = String(evidence.asset_id || evidence.chunk_id || "").toLowerCase();
  if (sourceType.includes("table") || internalId.includes("table")) return "表格";
  if (/image|drawing|figure|chart/.test(sourceType) || /image|drawing|figure|chart/.test(internalId)) return "图片";
  return "正文";
}

function isInternalDocumentId(value: string) {
  return /^doc-[a-z0-9-]+(?:#(?:page|chunk)=[^#\s]+)*(?:#chunk-\d+)?$/i.test(value);
}

function sourceDocumentTitle(evidence: EvidenceItem) {
  const candidates = [evidence.source_title, evidence.source, evidence.title, evidence.document_id];
  const title = candidates.map((value) => String(value || "").trim()).find((value) => value && !isInternalDocumentId(value));
  return title || "未命名文档";
}

export function CitationPanel({
  citations = [],
  evidenceItems,
  selectedEvidenceId,
  onSelectEvidence,
}: {
  citations?: Citation[];
  evidenceItems?: EvidenceItem[];
  selectedEvidenceId?: string;
  onSelectEvidence?: (evidenceId: AnswerReference) => void;
}) {
  const items = useMemo<EvidenceItem[]>(
    () =>
      (evidenceItems?.length
        ? evidenceItems
        : citations.map((citation, index) => ({
            ...citation,
            citation_id: citationKey(citation, index),
          }))
      ).map((evidence) => ({
        ...evidence,
        evidence_id: displayEvidenceId(evidence) || undefined,
      })),
    [citations, evidenceItems]
  );

  const selectedIndex = useMemo(
    () => items.findIndex((evidence) => displayEvidenceId(evidence) === selectedEvidenceId),
    [items, selectedEvidenceId]
  );

  if (!items.length) {
    return (
      <aside className="citation-panel">
        <h2>答案来源</h2>
        <p className="muted-text">提交问题后，这里展示用于生成答案的来源。</p>
      </aside>
    );
  }

  return (
    <aside className="citation-panel">
      <h2>答案来源</h2>
      <div className="citation-card-list">
        {items.map((evidence, index) => {
          const nextEvidenceId = displayEvidenceId(evidence);
          const selected = index === selectedIndex || nextEvidenceId === selectedEvidenceId;
          return (
            <button
              className={`citation-card evidence-card${selected ? " selected" : ""}`}
              type="button"
              key={`${nextEvidenceId || evidence.citation_id || evidence.id || evidence.chunk_id || "source"}-${index}`}
              aria-pressed={selected}
              onClick={() => {
                if (nextEvidenceId) onSelectEvidence?.(nextEvidenceId);
              }}
            >
              <span className="citation-number">{nextEvidenceId ? `[${nextEvidenceId}]` : "未绑定"}</span>
              <strong>{sourceDocumentTitle(evidence)}</strong>
              <span className="citation-field">
                <b>页码</b>
                <span>{formatPageLabel(evidence.page_idx)}</span>
              </span>
              <span className="citation-field">
                <b>资料类型</b>
                <span>{sourceTypeLabel(evidence)}</span>
              </span>
              <span className="citation-action-hint">查看来源资料</span>
            </button>
          );
        })}
      </div>
    </aside>
  );
}
