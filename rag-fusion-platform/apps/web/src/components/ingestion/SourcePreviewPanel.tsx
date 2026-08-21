import { Fragment, useEffect, useRef, type KeyboardEvent } from "react";
import type { OriginalViewBlock } from "../../api/ingestion";

function readableText(text?: string | null) {
  if (!text) return "";
  return text.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
}

function renderOriginalContent(block: OriginalViewBlock) {
  if (block.kind === "table") {
    const rows = block.table?.rows || [];
    return (
      <div className="original-placeholder">
        <strong>表格占位</strong>
        {rows.length ? (
          <table className="structured-table">
            <tbody>
              {rows.map((row, rowIndex) => (
                <tr key={`row-${rowIndex}`}>
                  {row.map((cell, cellIndex) => (
                    <td colSpan={cell.colspan || 1} rowSpan={cell.rowspan || 1} key={`cell-${rowIndex}-${cellIndex}`}>
                      {cell.text || ""}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p>{readableText(block.text) || "该位置包含表格，等待结构化数据。"}</p>
        )}
      </div>
    );
  }

  if (block.kind === "image") {
    return (
      <div className="original-placeholder">
        <strong>图片占位</strong>
        {block.caption ? <p>{readableText(block.caption)}</p> : null}
        {block.ocr_text ? <p>OCR：{readableText(block.ocr_text)}</p> : null}
        {!block.caption && !block.ocr_text ? <p>该位置包含图片，暂无 caption 或 OCR 文本。</p> : null}
      </div>
    );
  }

  return <p>{readableText(block.text || block.caption || block.ocr_text) || "该解析位置暂无可读文本。"}</p>;
}

function handleOriginalKeyDown(
  event: KeyboardEvent<HTMLElement>,
  originalId: string,
  onSelectOriginal: (originalId: string) => void
) {
  if (event.key !== "Enter" && event.key !== " ") return;
  event.preventDefault();
  onSelectOriginal(originalId);
}

function pageLabel(pageIndex?: number | null) {
  if (pageIndex === null || pageIndex === undefined) return "来源文档页码未知";
  return `来源文档第 ${pageIndex + 1} 页`;
}

export function SourcePreviewPanel({
  blocks,
  sourceDocumentUrl: _sourceDocumentUrl,
  sourceViewLabel = "解析文本视图",
  sourceViewNote = "滚动阅读解析文本视图；页段标记来自原始文档位置，内容以解析器输出为准。",
  selectedOriginalId,
  hoveredOriginalId,
  selectedChunkOriginalIds = [],
  hoveredChunkOriginalIds = [],
  onSelectOriginal,
  onHoverOriginal,
}: {
  blocks: OriginalViewBlock[];
  sourceDocumentUrl?: string | null;
  sourceViewLabel?: string;
  sourceViewNote?: string;
  selectedOriginalId?: string | null;
  hoveredOriginalId?: string | null;
  selectedChunkOriginalIds?: string[];
  hoveredChunkOriginalIds?: string[];
  onSelectOriginal: (originalId: string) => void;
  onHoverOriginal: (originalId: string | null) => void;
}) {
  const originalRefs = useRef(new Map<string, HTMLElement>());

  useEffect(() => {
    if (!selectedOriginalId) return;
    originalRefs.current.get(selectedOriginalId)?.scrollIntoView({ block: "center" });
  }, [selectedOriginalId]);

  return (
    <section className="source-preview-panel">
      <header className="panel-title-row">
        <div>
          <span>解析结果</span>
          <h2>{sourceViewLabel}</h2>
        </div>
        <strong>{blocks.length ? `${blocks.length} 个解析段` : "等待解析"}</strong>
      </header>

      {!blocks.length ? (
        <p className="muted-text">点击解析预览后，这里展示由解析器输出的文本、页段、表格和图片占位。</p>
      ) : (
        <>
          <p className="source-preview-hint">{sourceViewNote}</p>
          <article className="original-document-flow continuous-original-flow" aria-label={sourceViewLabel}>
            {blocks.map((block, index) => {
              const isSelected = selectedOriginalId === block.id || selectedChunkOriginalIds.includes(block.id);
              const isHovered = hoveredOriginalId === block.id || hoveredChunkOriginalIds.includes(block.id);
              const previousPage = index > 0 ? blocks[index - 1].page_idx : undefined;
              const showPageBreak = index === 0 || previousPage !== block.page_idx;
              return (
                <Fragment key={block.id}>
                  {showPageBreak ? <div className="original-page-break">{pageLabel(block.page_idx)}</div> : null}
                  <div
                    role="button"
                    tabIndex={0}
                    aria-label={pageLabel(block.page_idx)}
                    className={`original-block original-flow-segment ${isSelected ? "is-selected" : ""} ${
                      isHovered ? "is-hovered" : ""
                    }`}
                    ref={(element) => {
                      if (element) {
                        originalRefs.current.set(block.id, element);
                      } else {
                        originalRefs.current.delete(block.id);
                      }
                    }}
                    onClick={() => onSelectOriginal(block.id)}
                    onKeyDown={(event) => handleOriginalKeyDown(event, block.id, onSelectOriginal)}
                    onMouseEnter={() => onHoverOriginal(block.id)}
                    onMouseLeave={() => onHoverOriginal(null)}
                  >
                    {renderOriginalContent(block)}
                  </div>
                </Fragment>
              );
            })}
          </article>
        </>
      )}
    </section>
  );
}
