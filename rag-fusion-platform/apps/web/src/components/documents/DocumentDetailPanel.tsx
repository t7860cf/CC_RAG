import { ChunkPreviewList } from "./ChunkPreviewList";
import type { DocumentChunk, DocumentRecord } from "../../api/documents";

type ChunkQuality = NonNullable<DocumentRecord["chunk_quality"]>;

const qualityFields: Array<[string, keyof ChunkQuality]> = [
  ["chunk 总数", "total_chunks"],
  ["平均字数", "average_chars"],
  ["最短", "min_chars"],
  ["最长", "max_chars"],
  ["过短", "short_chunks"],
  ["过长", "long_chunks"],
  ["疑似乱码", "possible_garbled_chunks"],
  ["疑似噪声", "possible_noise_chunks"],
];

export function DocumentDetailPanel({
  document,
  chunks = [],
}: {
  document?: DocumentRecord | null;
  chunks?: DocumentChunk[];
}) {
  const chunk_quality = document?.chunk_quality;

  return (
    <section className="document-detail">
      <h2>文档详情</h2>
      <p>{document?.title || document?.source_name || "选择一个文档查看详情。"}</p>
      <section className="chunk-quality">
        <h3>chunk 质量摘要</h3>
        <div className="quality-grid">
          {qualityFields.map(([label, key]) => (
            <div key={key}>
              <span>{label}</span>
              <strong>{chunk_quality?.[key] ?? "-"}</strong>
            </div>
          ))}
        </div>
        {chunk_quality?.warnings?.length ? <p>{chunk_quality.warnings.join("；")}</p> : null}
      </section>
      <ChunkPreviewList chunks={chunks} />
    </section>
  );
}
