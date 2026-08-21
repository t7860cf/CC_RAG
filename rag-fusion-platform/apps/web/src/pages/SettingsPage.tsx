import { useEffect, useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, Download, Eye, X } from "lucide-react";
import {
  getOperationEventTrends,
  getOperationEvents,
  getUsageSummary,
  operationEventsExportUrl,
  type OperationEventTrend,
  type UsageBreakdown,
  type UsageEvent,
  type UsageEventFilters,
  type UsageSummary,
} from "../api/usage";

const PAGE_SIZE = 25;

function metricValue(value: number | null) {
  return value === null ? "-" : value.toLocaleString("zh-CN");
}

function formatUpdatedAt(value: string | null) {
  if (!value) return "未返回";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("zh-CN", { hour12: false });
}

function localDateString() {
  const now = new Date();
  const year = now.getFullYear();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function UsageBreakdownTable({ title, rows }: { title: string; rows: UsageBreakdown[] }) {
  return (
    <section className="usage-breakdown-card">
      <h3>{title}</h3>
      {rows.length ? (
        <div className="usage-breakdown-list">
          {rows.map((row) => (
            <div className="usage-breakdown-row" key={row.name}>
              <strong>{row.name}</strong>
              <span>{metricValue(row.calls)} 次</span>
              <span>{metricValue(row.tokens)} token</span>
              <span>hit {metricValue(row.cacheHits)}</span>
              <span>miss {metricValue(row.cacheMisses)}</span>
            </div>
          ))}
        </div>
      ) : (
        <p className="muted-text">当前筛选范围内没有真实模型调用。</p>
      )}
    </section>
  );
}

function OperationTrend({ rows }: { rows: OperationEventTrend[] }) {
  const maxEvents = Math.max(1, ...rows.map((row) => row.totalEvents || 0));
  return (
    <section className="usage-trend-panel">
      <h3>操作趋势</h3>
      {rows.length ? (
        <div className="usage-trend-list">
          {rows.map((row) => (
            <div className="usage-trend-row" key={row.bucket}>
              <time>{row.bucket}</time>
              <div className="usage-trend-track" aria-label={`${row.bucket} 共 ${row.totalEvents || 0} 条事件`}>
                <span style={{ width: `${Math.max(3, ((row.totalEvents || 0) / maxEvents) * 100)}%` }} />
              </div>
              <strong>{metricValue(row.totalEvents)}</strong>
              <span>{metricValue(row.modelCalls)} 次模型调用</span>
              <span>{metricValue(row.totalTokens)} token</span>
            </div>
          ))}
        </div>
      ) : (
        <p className="muted-text">当前筛选范围内没有操作事件。</p>
      )}
    </section>
  );
}

function OperationEventTable({ rows, onInspect }: { rows: UsageEvent[]; onInspect: (row: UsageEvent) => void }) {
  return (
    <div className="usage-events-table">
      <div className="usage-events-row usage-events-header">
        <span>时间</span>
        <span>类型 / 阶段</span>
        <span>操作 / 模型</span>
        <span>关联范围</span>
        <span>状态</span>
        <span>token</span>
        <span>详情</span>
      </div>
      {rows.map((row) => (
        <div className="usage-events-row" key={row.id}>
          <span>{formatUpdatedAt(row.createdAt)}</span>
          <span>{row.eventKind}<small>{row.stage || "-"}</small></span>
          <span>{row.operation}<small>{row.model}</small></span>
          <span>{row.knowledgeBaseId || "-"}<small>{row.documentId || row.queryId || row.taskId || "-"}</small></span>
          <span>{row.status}<small>{row.attributionMethod || "-"}</small></span>
          <span>{metricValue(row.totalTokens)}</span>
          <button className="icon-button" type="button" title="查看关联详情" onClick={() => onInspect(row)}>
            <Eye size={16} aria-hidden="true" />
          </button>
        </div>
      ))}
    </div>
  );
}

function EventDetailDrawer({ event, onClose }: { event: UsageEvent; onClose: () => void }) {
  const fields = [
    ["事件 ID", event.id],
    ["相关性 ID", event.correlationId],
    ["父事件", event.parentEventId],
    ["重试次数", event.attempt],
    ["知识库", event.knowledgeBaseId],
    ["文档", event.documentId],
    ["任务", event.taskId],
    ["查询", event.queryId],
    ["生命周期操作", event.lifecycleOperationId],
    ["归属方式", event.attributionMethod],
    ["耗时", event.elapsedSeconds === null ? null : `${event.elapsedSeconds.toFixed(3)} 秒`],
    ["错误", event.errorMessage],
  ];
  return (
    <aside className="usage-detail-drawer" aria-label="操作事件详情">
      <header>
        <div><span>操作事件</span><h3>{event.operation}</h3></div>
        <button className="icon-button" type="button" title="关闭详情" onClick={onClose}>
          <X size={18} aria-hidden="true" />
        </button>
      </header>
      <dl>
        {fields.map(([label, value]) => (
          <div key={String(label)}><dt>{label}</dt><dd>{value === null || value === "" ? "未返回" : String(value)}</dd></div>
        ))}
      </dl>
    </aside>
  );
}

export function SettingsPage() {
  const today = localDateString();
  const [draftFilters, setDraftFilters] = useState<UsageEventFilters>({ dateFrom: today, dateTo: today });
  const [filters, setFilters] = useState<UsageEventFilters>({ dateFrom: today, dateTo: today, limit: PAGE_SIZE, offset: 0 });
  const [bucket, setBucket] = useState<"hour" | "day">("hour");
  const [usage, setUsage] = useState<UsageSummary | null>(null);
  const [events, setEvents] = useState<UsageEvent[]>([]);
  const [eventTotal, setEventTotal] = useState(0);
  const [trends, setTrends] = useState<OperationEventTrend[]>([]);
  const [selectedEvent, setSelectedEvent] = useState<UsageEvent | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    async function load() {
      try {
        setIsLoading(true);
        setError("");
        const [summary, eventPage, trendRows] = await Promise.all([
          getUsageSummary(undefined, filters.dateTo || today),
          getOperationEvents(undefined, filters),
          getOperationEventTrends(undefined, filters, bucket),
        ]);
        if (!active) return;
        setUsage(summary);
        setEvents(eventPage.items);
        setEventTotal(eventPage.total);
        setTrends(trendRows);
      } catch (loadError) {
        if (!active) return;
        setUsage(null);
        setEvents([]);
        setTrends([]);
        setEventTotal(0);
        setError(loadError instanceof Error ? loadError.message : "审计接口暂不可用");
      } finally {
        if (active) setIsLoading(false);
      }
    }
    load();
    return () => { active = false; };
  }, [bucket, filters, today]);

  const currentPage = Math.floor((filters.offset || 0) / PAGE_SIZE) + 1;
  const pageCount = Math.max(1, Math.ceil(eventTotal / PAGE_SIZE));
  const exportUrl = useMemo(() => operationEventsExportUrl(undefined, filters), [filters]);

  function applyFilters() {
    setSelectedEvent(null);
    setFilters({ ...draftFilters, limit: PAGE_SIZE, offset: 0 });
  }

  function updateDraft(key: keyof UsageEventFilters, value: string) {
    setDraftFilters((current) => ({ ...current, [key]: value || undefined }));
  }

  return (
    <section className="page">
      <header className="page-header">
        <span>运行治理</span>
        <h1>系统配置 / 用量审计</h1>
        <p>模型账单与流程事件分别统计，并通过相关性 ID 追踪一次入库、查询或生命周期操作。</p>
      </header>

      <section className="usage-monitor-panel">
        <div className="panel-title-row">
          <div><span>阶段四审计</span><h2>操作与模型用量</h2></div>
          <strong>{isLoading ? "加载中" : formatUpdatedAt(usage?.updatedAt || null)}</strong>
        </div>

        <form className="usage-filter-bar" onSubmit={(event) => { event.preventDefault(); applyFilters(); }}>
          <label><span>开始日期</span><input type="date" value={draftFilters.dateFrom || ""} onChange={(event) => updateDraft("dateFrom", event.target.value)} /></label>
          <label><span>结束日期</span><input type="date" value={draftFilters.dateTo || ""} onChange={(event) => updateDraft("dateTo", event.target.value)} /></label>
          <label><span>知识库 ID</span><input value={draftFilters.knowledgeBaseId || ""} onChange={(event) => updateDraft("knowledgeBaseId", event.target.value)} /></label>
          <label><span>文档 ID</span><input value={draftFilters.documentId || ""} onChange={(event) => updateDraft("documentId", event.target.value)} /></label>
          <label><span>操作</span><input value={draftFilters.operation || ""} onChange={(event) => updateDraft("operation", event.target.value)} /></label>
          <label><span>阶段</span><input value={draftFilters.stage || ""} onChange={(event) => updateDraft("stage", event.target.value)} /></label>
          <label><span>服务商</span><input value={draftFilters.provider || ""} onChange={(event) => updateDraft("provider", event.target.value)} /></label>
          <label><span>模型</span><input value={draftFilters.model || ""} onChange={(event) => updateDraft("model", event.target.value)} /></label>
          <label><span>归因方式</span><input value={draftFilters.attributionMethod || ""} onChange={(event) => updateDraft("attributionMethod", event.target.value)} /></label>
          <label><span>事件类型</span><select value={draftFilters.eventKind || ""} onChange={(event) => updateDraft("eventKind", event.target.value)}><option value="">全部</option><option value="model_call">模型调用</option><option value="process">流程</option><option value="retry">重试</option><option value="guard">阻断</option></select></label>
          <label><span>状态</span><input value={draftFilters.status || ""} onChange={(event) => updateDraft("status", event.target.value)} /></label>
          <label><span>相关性 ID</span><input value={draftFilters.correlationId || ""} onChange={(event) => updateDraft("correlationId", event.target.value)} /></label>
          <button className="primary-button" type="submit">应用筛选</button>
        </form>

        {usage ? (
          <>
            <div className="usage-metric-grid">
              <article className="usage-metric-card"><span>模型调用</span><strong>{metricValue(usage.callsToday)}</strong></article>
              <article className="usage-metric-card"><span>模型 token</span><strong>{metricValue(usage.tokensToday)}</strong></article>
              <article className="usage-metric-card"><span>Cache hit</span><strong>{metricValue(usage.cacheHits)}</strong></article>
              <article className="usage-metric-card"><span>Cache miss</span><strong>{metricValue(usage.cacheMisses)}</strong></article>
            </div>
            <div className="usage-breakdown-grid">
              <UsageBreakdownTable title="按模型调用类型" rows={usage.byOperation} />
              <UsageBreakdownTable title="按模型" rows={usage.byModel} />
            </div>
          </>
        ) : error ? <p className="error-text">{error}</p> : null}

        <div className="usage-section-toolbar">
          <div className="segmented-control" aria-label="趋势粒度">
            <button type="button" className={bucket === "hour" ? "active" : ""} onClick={() => setBucket("hour")}>小时</button>
            <button type="button" className={bucket === "day" ? "active" : ""} onClick={() => setBucket("day")}>天</button>
          </div>
          <a className="secondary-button" href={exportUrl}><Download size={16} aria-hidden="true" />导出 CSV</a>
        </div>
        <OperationTrend rows={trends} />

        <section className="usage-events-card">
          <div className="usage-section-toolbar"><h3>操作事件</h3><span>共 {eventTotal.toLocaleString("zh-CN")} 条</span></div>
          {events.length ? <OperationEventTable rows={events} onInspect={setSelectedEvent} /> : <p className="muted-text">当前筛选范围内没有操作事件。</p>}
          <div className="usage-pagination">
            <button className="icon-button" type="button" title="上一页" disabled={currentPage <= 1} onClick={() => setFilters((current) => ({ ...current, offset: Math.max(0, (current.offset || 0) - PAGE_SIZE) }))}><ChevronLeft size={17} aria-hidden="true" /></button>
            <span>第 {currentPage} / {pageCount} 页</span>
            <button className="icon-button" type="button" title="下一页" disabled={currentPage >= pageCount} onClick={() => setFilters((current) => ({ ...current, offset: (current.offset || 0) + PAGE_SIZE }))}><ChevronRight size={17} aria-hidden="true" /></button>
          </div>
        </section>
        {selectedEvent ? <EventDetailDrawer event={selectedEvent} onClose={() => setSelectedEvent(null)} /> : null}
      </section>
    </section>
  );
}
