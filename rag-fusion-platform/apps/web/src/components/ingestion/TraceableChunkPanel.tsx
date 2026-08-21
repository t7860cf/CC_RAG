import { useEffect, useRef } from "react";
import type { TraceableChunk } from "../../api/ingestion";
import { readableSourceText } from "../../utils/readableSourceText";

function pageRange(chunk: TraceableChunk) {
  if (chunk.page_start === null || chunk.page_start === undefined) return "-";
  if (chunk.page_end === null || chunk.page_end === undefined || chunk.page_end === chunk.page_start) {
    return `第 ${chunk.page_start + 1} 页`;
  }
  return `第 ${chunk.page_start + 1}-${chunk.page_end + 1} 页`;
}

function sourceTypeLabel(sourceType?: string) {
  const labels: Record<string, string> = {
    text: "文本",
    table: "表格",
    image: "图片",
    equation: "公式",
  };
  return sourceType ? labels[sourceType] || sourceType : "-";
}

export function TraceableChunkPanel({
  chunks,
  selectedChunkId,
  hoveredChunkId,
  linkedChunkIds = [],
  onSelectChunk,
  onHoverChunk,
}: {
  chunks: TraceableChunk[];
  selectedChunkId?: string | null;
  hoveredChunkId?: string | null;
  linkedChunkIds?: string[];
  onSelectChunk: (chunk: TraceableChunk) => void;
  onHoverChunk: (chunkId: string | null) => void;
}) {
  const chunkRefs = useRef(new Map<string, HTMLButtonElement>());

  useEffect(() => {
    if (!selectedChunkId) return;
    chunkRefs.current.get(selectedChunkId)?.scrollIntoView({ block: "center" });
  }, [selectedChunkId]);

  return (
    <section className="traceable-chunk-panel">
      <header className="panel-title-row">
        <div>
          <span>右栏</span>
          <h2>解析候选块预览</h2>
        </div>
        <strong>{chunks.length ? `${chunks.length} 段` : "等待解析"}</strong>
      </header>
      {!chunks.length ? (
        <div className="chunk-panel-empty">
          <strong>等待解析</strong>
          <p>点击解析预览后，这里展示上游解析候选块；正式入库后的最终 chunk 由 LightRAG 索引完成后生成。</p>
        </div>
      ) : (
        <div className="chunk-list">
          {chunks.map((chunk) => {
            const flags = chunk.quality_flags?.length ? chunk.quality_flags : [];
            const hasSourceBlocks = Boolean(chunk.source_block_ids?.length);
            const isSelected = selectedChunkId === chunk.id;
            const isHovered = hoveredChunkId === chunk.id;
            const isLinked = linkedChunkIds.includes(chunk.id);
            return (
              <button
                type="button"
                className={`chunk-item traceable-chunk ${isSelected ? "is-selected" : ""} ${
                  isHovered ? "is-hovered" : ""
                } ${isLinked ? "is-linked" : ""}`}
                key={chunk.id}
                ref={(element) => {
                  if (element) {
                    chunkRefs.current.set(chunk.id, element);
                  } else {
                    chunkRefs.current.delete(chunk.id);
                  }
                }}
                onClick={() => onSelectChunk(chunk)}
                onMouseEnter={() => onHoverChunk(chunk.id)}
                onMouseLeave={() => onHoverChunk(null)}
              >
                <strong>段落 {chunk.chunk_index + 1}</strong>
                <span>页码：{pageRange(chunk)}</span>
                <span>来源位置：{sourceTypeLabel(chunk.source_type)}</span>
                <span>字数：{chunk.char_count}</span>
                {!hasSourceBlocks ? <span className="error-text">来源映射缺失，不能确认入库。</span> : null}
                {flags.length ? (
                  <div className="quality-flags" aria-label="提示">
                    {flags.map((qualityFlag) => (
                      <span className="qualityFlag" key={qualityFlag}>
                        {qualityFlag}
                      </span>
                    ))}
                  </div>
                ) : null}
                <p>{readableSourceText(chunk.text)}</p>
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
}
