import { useEffect, useState } from "react";
import { getCapabilities, type CapabilitiesResponse } from "../../api/capabilities";

type CapabilityView = {
  name: string;
  status: string;
  detail: string;
};

const fallbackCapabilities: CapabilityView[] = [
  { name: "Product API", status: "未知", detail: "能力接口暂未就绪" },
  { name: "LightRAG", status: "未知", detail: "等待产品 API 返回 LightRAG 状态" },
  { name: "RAG-Anything", status: "未知", detail: "等待产品 API 返回 RAG-Anything 状态" },
];

const capabilityStatusLabels: Record<string, string> = {
  "available": "可用",
  "configured": "已配置",
  "ready": "就绪",
  "ok": "正常",
  "healthy": "正常",
  "unavailable": "不可用",
  "missing": "未配置",
  "unknown": "未知",
  "true": "可用",
  "false": "不可用",
};

function formatCapabilityStatus(value: unknown) {
  const key = String(value ?? "unknown").toLowerCase();
  return capabilityStatusLabels[key] || String(value || "未知");
}

function formatCapabilityDetail(value: unknown) {
  const text = String(value || "等待能力信息");
  if (/Product API is running/i.test(text)) return "产品 API 正在运行";
  if (/LightRAG remains the active indexing and retrieval adapter/i.test(text)) {
    return "LightRAG 正在负责索引和检索";
  }
  if (/RAG-Anything adapter source is available/i.test(text)) return "RAG-Anything 适配器源码已就绪";
  if (/adapter source is available/i.test(text)) return "适配器源码已就绪";
  if (/root is configured/i.test(text)) return "根目录已配置，适配器入口待完善";
  if (/not configured|does not exist/i.test(text)) return "根目录未配置或不存在";
  if (/available/i.test(text)) return "能力可用";
  if (/configured/i.test(text)) return "已完成配置";
  return text;
}

function normalizeCapability(data: CapabilitiesResponse | null, key: string, name: string): CapabilityView {
  const source = data?.[key] || {};
  const rawStatus = source.status || source.state || source.available || "unknown";
  const rawDetail = source.message || source.detail || source.version || source.endpoint;
  return {
    name,
    status: formatCapabilityStatus(rawStatus),
    detail: formatCapabilityDetail(rawDetail),
  };
}

export function CapabilityStatusPanel() {
  const [capabilities, setCapabilities] = useState(fallbackCapabilities);

  useEffect(() => {
    getCapabilities()
      .then((data) =>
        setCapabilities([
          normalizeCapability(data, "product_api", "Product API"),
          normalizeCapability(data, "lightrag", "LightRAG"),
          normalizeCapability(data, "rag_anything", "RAG-Anything"),
        ])
      )
      .catch(() => setCapabilities(fallbackCapabilities));
  }, []);

  return (
    <section className="context-section">
      <h2>能力源状态</h2>
      <div className="capability-list">
        {capabilities.map((item) => (
          <div className="capability-card" key={item.name}>
            <strong>{item.name}</strong>
            <span>{item.status}</span>
            <p>{item.detail}</p>
          </div>
        ))}
      </div>
    </section>
  );
}
