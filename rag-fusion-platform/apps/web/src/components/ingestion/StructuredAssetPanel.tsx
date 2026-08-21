import type { DocumentAsset } from "../../api/ingestion";

function assetLabel(assetType?: string) {
  const labels: Record<string, string> = {
    table: "表格",
    image: "图片",
    equation: "公式",
  };
  return assetType ? labels[assetType] || assetType : "解析附件";
}

function tablePreview(asset: DocumentAsset) {
  const rows = asset.table_json?.rows || asset.table?.rows || [];
  const firstCells = rows[0]?.map((cell) => cell.text).filter(Boolean) || [];
  return firstCells.length ? firstCells.join(" / ") : "已识别表格，表格预览后续完善。";
}

export function StructuredAssetPanel({ assets }: { assets: DocumentAsset[] }) {
  const tableCount = assets.filter((asset) => asset.asset_type === "table").length;
  const imageCount = assets.filter((asset) => asset.asset_type === "image").length;

  return (
    <details className="structured-asset-panel">
      <summary>
        <span>查看解析附件</span>
        <strong>
          解析附件：表格 {tableCount} 个 / 图片 {imageCount} 个
        </strong>
      </summary>
      <p className="muted-text">默认折叠。需要核对表格、图片或公式来源时再展开查看。</p>
      {!assets.length ? (
        <p className="muted-text">暂无解析附件。</p>
      ) : (
        <div className="asset-list">
          {assets.map((asset) => (
            <article className="asset-card" key={asset.id}>
              <strong>
                {assetLabel(asset.asset_type)} · 第 {(asset.page_idx ?? 0) + 1} 页
              </strong>
              {asset.bbox?.length ? <span>位置：{asset.bbox.join(", ")}</span> : null}
              {asset.asset_type === "table" ? <p>{tablePreview(asset)}</p> : null}
              {asset.asset_type === "image" ? (
                <p>{asset.caption || asset.ocr_text || "已识别图片来源，图片预览后续完善。"}</p>
              ) : null}
            </article>
          ))}
        </div>
      )}
    </details>
  );
}
