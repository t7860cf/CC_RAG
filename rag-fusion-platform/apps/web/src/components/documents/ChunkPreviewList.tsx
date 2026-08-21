import type { DocumentChunk } from "../../api/documents";
import { readableSourceText } from "../../utils/readableSourceText";

export function ChunkPreviewList({ chunks = [] }: { chunks?: DocumentChunk[] }) {
  if (!chunks.length) {
    return <p>暂无可预览片段。</p>;
  }

  return (
    <div className="chunk-list">
      {chunks.map((chunk) => {
        const flags = chunk.quality_flags?.length ? chunk.quality_flags : [];
        const previewText = readableSourceText(chunk.content || chunk.text);
        const sourceLabel = chunk.source_name || chunk.source_type || "-";
        return (
          <article className="chunk-item" key={chunk.id || chunk.chunk_index}>
            <strong>
              片段 {chunk.chunk_index + 1} | {chunk.char_count} 字
            </strong>
            <span>来源：{sourceLabel}</span>
            {flags.length ? (
              <div className="quality-flags">
                {flags.map((qualityFlag) => (
                  <span className="qualityFlag" key={qualityFlag}>
                    {qualityFlag}
                  </span>
                ))}
              </div>
            ) : null}
            <p>{previewText || "暂无可预览文本"}</p>
          </article>
        );
      })}
    </div>
  );
}
