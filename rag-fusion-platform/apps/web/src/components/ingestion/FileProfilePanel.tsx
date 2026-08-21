import type { FileProfile, Recommendation } from "../../api/ingestion";

function boolLabel(value?: boolean | null) {
  if (value === null || value === undefined) return "-";
  return value ? "是" : "否";
}

function sourceLabel(value?: string | null) {
  const labels: Record<string, string> = {
    upload_basic: "产品入库前检查",
    raganything_parse: "RAG-Anything/MinerU",
    product_plain_text_adapter: "产品文本适配器",
    product_legacy: "产品旧版检测",
    product_upload: "产品入库前检查",
    product_store: "产品数据记录",
    system_default: "系统默认配置",
    raganything_request: "RAG-Anything 请求参数",
    upstream: "上游事实源",
    product_precheck: "产品入库前检查",
    product_adapter: "产品适配器",
    product_estimated: "产品估算",
  };
  return value ? labels[value] || value : "-";
}

function tableDensityLabel(value?: string | null) {
  const labels: Record<string, string> = {
    unknown: "待上游解析确认",
    none: "未发现表格块",
    low: "少量表格块",
    medium: "中等表格块",
    high: "表格块较多",
  };
  return value ? labels[value] || value : "-";
}

function compactCounts(counts?: Record<string, number> | null) {
  if (!counts || !Object.keys(counts).length) return "-";
  return Object.entries(counts)
    .filter(([, value]) => value > 0)
    .map(([key, value]) => `${key}: ${value}`)
    .join(" / ");
}

function confidenceLabel(value?: number | string | null) {
  if (typeof value === "number") return `${Math.round(value > 1 ? value : value * 100)}%`;
  const labels: Record<string, string> = {
    upstream: "高，来自上游解析结果",
    product_precheck: "中，来自产品入库前检查",
    product_adapter: "中，来自产品适配器",
    product_estimated: "低，产品估算",
  };
  return value ? labels[value] || value : "未提供";
}

function fieldSourceNote(profile: FileProfile | null | undefined, key: string) {
  const source = profile?.field_sources?.[key] || profile?.profile_source || profile?.source_confidence;
  const confidence = profile?.field_confidences?.[key] ?? profile?.field_confidence?.[key] ?? profile?.source_confidence;
  return `来源：${sourceLabel(source)}；可信度：${confidenceLabel(confidence)}`;
}

function upstreamFields(profile?: FileProfile | null) {
  return [
    { key: "profile_source", label: "事实源", value: sourceLabel(profile?.profile_source) },
    { key: "content_block_count", label: "解析块数", value: profile?.content_block_count ?? "-" },
    { key: "content_type_counts", label: "块类型统计", value: compactCounts(profile?.content_type_counts) },
    { key: "page_count", label: "页数", value: profile?.page_count ?? "-" },
    { key: "has_text_layer", label: "文本块", value: boolLabel(profile?.has_text_layer) },
    { key: "table_density", label: "表格块", value: tableDensityLabel(profile?.table_density) },
    { key: "image_count", label: "图片块", value: profile?.image_count ?? 0 },
    { key: "equation_likely", label: "公式块", value: boolLabel(profile?.equation_likely) },
  ];
}

function precheckFields(profile?: FileProfile | null) {
  return [
    { key: "file_type", label: "文件类型", value: profile?.file_type || "-" },
    { key: "file_size_bytes", label: "文件大小", value: profile?.file_size_bytes ?? "-" },
    { key: "duplicate_state", label: "重复状态", value: profile?.duplicate_state || "none" },
    { key: "source_confidence", label: "当前阶段", value: sourceLabel(profile?.source_confidence) },
  ];
}

export function FileProfilePanel({
  profile,
  showUpstreamProfile = false,
}: {
  profile?: FileProfile | null;
  recommendation?: Recommendation | null;
  showUpstreamProfile?: boolean;
}) {
  if (!profile) {
    return <p className="muted-text">上传文件后只展示入库前检查；生成画像后展示上游画像字段。</p>;
  }
  const hasUpstreamProfile =
    showUpstreamProfile &&
    (profile?.profile_source === "raganything_parse" ||
      profile?.profile_source === "product_plain_text_adapter" ||
      Boolean(profile?.content_block_count && profile.content_block_count > 0));

  return (
    <section className="profile-panel">
      {hasUpstreamProfile ? (
        <section className="profile-readable-section">
          <h3>上游画像字段</h3>
          <dl className="profile-compact-grid">
            {upstreamFields(profile).map((item) => (
              <div data-field={item.key} key={item.key}>
                <dt>{item.label}</dt>
                <dd>
                  <span>{item.value}</span>
                  <small>{fieldSourceNote(profile, item.key)}</small>
                </dd>
              </div>
            ))}
          </dl>
        </section>
      ) : null}

      <section className="profile-readable-section">
        <h3>入库前检查</h3>
        <dl className="profile-compact-grid">
          {precheckFields(profile).map((item) => (
            <div data-field={item.key} key={item.key}>
              <dt>{item.label}</dt>
              <dd>{item.value}</dd>
            </div>
          ))}
        </dl>
      </section>
    </section>
  );
}
