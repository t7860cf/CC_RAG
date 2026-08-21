import { ApiError, requestJson } from "./client";

type RawUsageSummary = Record<string, unknown>;
type RawUsageEvent = Record<string, unknown>;

export type UsageBreakdown = {
  name: string;
  calls: number | null;
  tokens: number | null;
  cacheHits: number | null;
  cacheMisses: number | null;
};

export type UsageSummary = {
  callsToday: number | null;
  tokensToday: number | null;
  cacheHits: number | null;
  cacheMisses: number | null;
  updatedAt: string | null;
  byOperation: UsageBreakdown[];
  byModel: UsageBreakdown[];
};

export type UsageEvent = {
  id: string;
  createdAt: string | null;
  provider: string;
  model: string;
  operation: string;
  status: string;
  totalTokens: number | null;
  cacheHit: boolean | null;
  knowledgeBaseId: string | null;
  documentId: string | null;
  elapsedSeconds: number | null;
  errorMessage: string | null;
  eventKind: string;
  stage: string;
  taskId: string | null;
  queryId: string | null;
  lifecycleOperationId: string | null;
  correlationId: string | null;
  parentEventId: string | null;
  attempt: number | null;
  attributionMethod: string | null;
};

export type OperationEventPage = {
  items: UsageEvent[];
  total: number;
  limit: number;
  offset: number;
};

export type OperationEventTrend = {
  bucket: string;
  totalEvents: number | null;
  modelCalls: number | null;
  totalTokens: number | null;
  failedEvents: number | null;
  retryEvents: number | null;
};

export type UsageEventFilters = {
  date?: string;
  knowledgeBaseId?: string;
  operation?: string;
  model?: string;
  limit?: number;
  dateFrom?: string;
  dateTo?: string;
  documentId?: string;
  taskId?: string;
  queryId?: string;
  lifecycleOperationId?: string;
  correlationId?: string;
  stage?: string;
  eventKind?: string;
  provider?: string;
  status?: string;
  attributionMethod?: string;
  offset?: number;
};

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};
}

function numberValue(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function firstNumber(values: unknown[]): number | null {
  for (const value of values) {
    const next = numberValue(value);
    if (next !== null) return next;
  }
  return null;
}

function stringValue(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value : null;
}

function localToday() {
  const now = new Date();
  const year = now.getFullYear();
  const month = String(now.getMonth() + 1).padStart(2, "0");
  const day = String(now.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function withDate(path: string, date: string) {
  return `${path}?date=${encodeURIComponent(date)}`;
}

function withQuery(path: string, params: Record<string, string | number | undefined>) {
  const query = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== "") query.set(key, String(value));
  });
  const text = query.toString();
  return text ? `${path}?${text}` : path;
}

function normalizeBreakdown(value: unknown): UsageBreakdown[] {
  const groups = asRecord(value);
  return Object.entries(groups)
    .map(([name, rawGroup]) => {
      const group = asRecord(rawGroup);
      return {
        name,
        calls: firstNumber([group.calls, group.call_count, group.total_calls]),
        tokens: firstNumber([group.total_tokens, group.token_count]),
        cacheHits: firstNumber([group.cache_hit, group.cache_hits]),
        cacheMisses: firstNumber([group.cache_miss, group.cache_misses]),
      };
    })
    .sort((left, right) => (right.tokens || 0) - (left.tokens || 0));
}

function isEndpointMissing(error: unknown) {
  return error instanceof ApiError && (error.status === 404 || error.status === 501);
}

async function requestUsage(path: string, apiBase?: string) {
  try {
    return await requestJson<RawUsageSummary>(path, {}, apiBase);
  } catch (error) {
    if (isEndpointMissing(error)) return null;
    throw error;
  }
}

export function normalizeUsageSummary(raw?: RawUsageSummary | null): UsageSummary | null {
  if (!raw) return null;

  const root = asRecord(raw);
  const today = asRecord(root.today || root.daily || root.summary || raw);
  const cache = asRecord(today.cache || root.cache);
  const tokenObject = asRecord(today.tokens || root.tokens);

  const summary: UsageSummary = {
    callsToday: firstNumber([
      today.calls,
      today.call_count,
      today.request_count,
      root.calls_today,
      root.requests_today,
    ]),
    tokensToday: firstNumber([
      today.total_tokens,
      today.token_count,
      tokenObject.total,
      root.tokens_today,
      root.total_tokens_today,
    ]),
    cacheHits: firstNumber([cache.hit, cache.hits, today.cache_hit, today.cache_hits, root.cache_hits]),
    cacheMisses: firstNumber([cache.miss, cache.misses, today.cache_miss, today.cache_misses, root.cache_misses]),
    updatedAt: stringValue(today.updated_at || root.updated_at || root.generated_at),
    byOperation: normalizeBreakdown(root.by_operation || today.by_operation),
    byModel: normalizeBreakdown(root.by_model || today.by_model),
  };

  return Object.values(summary).some((value) => value !== null) ? summary : null;
}

export function normalizeUsageEvents(raw?: unknown): UsageEvent[] {
  if (!Array.isArray(raw)) return [];
  return raw.map((item, index) => {
    const event = asRecord(item);
    return {
      id: stringValue(event.id) || `usage-${index + 1}`,
      createdAt: stringValue(event.created_at || event.createdAt),
      provider: stringValue(event.provider) || "unknown",
      model: stringValue(event.model) || "unknown",
      operation: stringValue(event.operation) || "unknown",
      status: stringValue(event.status) || "unknown",
      totalTokens: firstNumber([event.total_tokens, event.totalTokens]),
      cacheHit: typeof event.cache_hit === "boolean" ? event.cache_hit : null,
      knowledgeBaseId: stringValue(event.knowledge_base_id || event.knowledgeBaseId),
      documentId: stringValue(event.document_id || event.documentId),
      elapsedSeconds: firstNumber([event.elapsed_seconds, event.elapsedSeconds]),
      errorMessage: stringValue(event.error_message || event.errorMessage) || "",
      eventKind: stringValue(event.event_kind || event.eventKind) || "model_call",
      stage: stringValue(event.stage) || "",
      taskId: stringValue(event.task_id || event.taskId),
      queryId: stringValue(event.query_id || event.queryId),
      lifecycleOperationId: stringValue(event.lifecycle_operation_id || event.lifecycleOperationId),
      correlationId: stringValue(event.correlation_id || event.correlationId),
      parentEventId: stringValue(event.parent_event_id || event.parentEventId),
      attempt: firstNumber([event.attempt]),
      attributionMethod: stringValue(event.attribution_method || event.attributionMethod),
    };
  });
}

export function normalizeOperationEventsPage(raw?: unknown): OperationEventPage {
  const page = asRecord(raw);
  return {
    items: normalizeUsageEvents(page.items),
    total: numberValue(page.total) ?? 0,
    limit: numberValue(page.limit) ?? 100,
    offset: numberValue(page.offset) ?? 0,
  };
}

function operationFilterQuery(filters: UsageEventFilters, includePage = true) {
  return {
    date_from: filters.dateFrom,
    date_to: filters.dateTo,
    knowledge_base_id: filters.knowledgeBaseId,
    document_id: filters.documentId,
    task_id: filters.taskId,
    query_id: filters.queryId,
    lifecycle_operation_id: filters.lifecycleOperationId,
    correlation_id: filters.correlationId,
    operation: filters.operation,
    stage: filters.stage,
    event_kind: filters.eventKind,
    provider: filters.provider,
    model: filters.model,
    status: filters.status,
    attribution_method: filters.attributionMethod,
    limit: includePage ? filters.limit ?? 100 : undefined,
    offset: includePage ? filters.offset ?? 0 : undefined,
  };
}

export async function getOperationEvents(
  apiBase?: string,
  filters: UsageEventFilters = {}
): Promise<OperationEventPage> {
  const raw = await requestJson<unknown>(
    withQuery("/v1/operation-events", operationFilterQuery(filters)),
    {},
    apiBase
  );
  return normalizeOperationEventsPage(raw);
}

export async function getOperationEventTrends(
  apiBase?: string,
  filters: UsageEventFilters = {},
  bucket: "hour" | "day" = "day"
): Promise<OperationEventTrend[]> {
  const raw = asRecord(
    await requestJson<unknown>(
      withQuery("/v1/operation-events/trends", {
        ...operationFilterQuery(filters, false),
        bucket,
      }),
      {},
      apiBase
    )
  );
  if (!Array.isArray(raw.items)) return [];
  return raw.items.map((item) => {
    const trend = asRecord(item);
    return {
      bucket: stringValue(trend.bucket) || "",
      totalEvents: numberValue(trend.total_events),
      modelCalls: numberValue(trend.model_calls),
      totalTokens: numberValue(trend.total_tokens),
      failedEvents: numberValue(trend.failed_events),
      retryEvents: numberValue(trend.retry_events),
    };
  });
}

export function operationEventsExportUrl(apiBase?: string, filters: UsageEventFilters = {}) {
  const path = withQuery("/v1/operation-events/export.csv", operationFilterQuery(filters, false));
  return apiBase ? `${apiBase.replace(/\/$/, "")}${path}` : path;
}

export async function getUsageSummary(apiBase?: string, date = localToday()): Promise<UsageSummary | null> {
  const primary = await requestUsage(withDate("/v1/model-usage/summary", date), apiBase);
  if (primary) return normalizeUsageSummary(primary);

  const fallback = await requestUsage(withDate("/v1/usage", date), apiBase);
  return normalizeUsageSummary(fallback);
}

export async function getUsageEvents(apiBase?: string, filters: UsageEventFilters = {}): Promise<UsageEvent[]> {
  const raw = await requestJson<RawUsageEvent[]>(
    withQuery("/v1/model-usage/events", {
      date: filters.date || localToday(),
      knowledge_base_id: filters.knowledgeBaseId,
      operation: filters.operation,
      model: filters.model,
      limit: filters.limit ?? 100,
    }),
    {},
    apiBase
  );
  return normalizeUsageEvents(raw);
}
