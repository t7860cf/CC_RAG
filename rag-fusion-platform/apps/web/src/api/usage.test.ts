import { afterEach, describe, expect, it, vi } from "vitest";
import {
  getOperationEventTrends,
  getOperationEvents,
  getUsageEvents,
  getUsageSummary,
  normalizeOperationEventsPage,
  normalizeUsageEvents,
  normalizeUsageSummary,
  operationEventsExportUrl,
} from "./usage";

describe("usage api", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("normalizes today's usage without inventing missing values", () => {
    expect(
      normalizeUsageSummary({
        today: {
          calls: 7,
          total_tokens: 1200,
          cache: {
            hit: 4,
            miss: 3,
          },
        },
        by_operation: {
          query: { total_calls: 2, total_tokens: 900, cache_hit: 1, cache_miss: 1 },
        },
        by_model: {
          "embedding-v4": { total_calls: 5, total_tokens: 300, cache_hit: 3, cache_miss: 2 },
        },
      })
    ).toEqual({
      callsToday: 7,
      tokensToday: 1200,
      cacheHits: 4,
      cacheMisses: 3,
      updatedAt: null,
      byOperation: [
        { name: "query", calls: 2, tokens: 900, cacheHits: 1, cacheMisses: 1 },
      ],
      byModel: [
        { name: "embedding-v4", calls: 5, tokens: 300, cacheHits: 3, cacheMisses: 2 },
      ],
    });
  });

  it("returns an empty state when usage endpoints are not implemented", async () => {
    const requestedUrls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        requestedUrls.push(url);
        return new Response(JSON.stringify({ detail: "not found" }), {
          status: 404,
          statusText: "Not Found",
        });
      })
    );

    await expect(getUsageSummary("http://example.test", "2026-06-24")).resolves.toBeNull();
    expect(requestedUrls).toEqual([
      "http://example.test/v1/model-usage/summary?date=2026-06-24",
      "http://example.test/v1/usage?date=2026-06-24",
    ]);
  });

  it("normalizes model usage events for the detail table", () => {
    expect(
      normalizeUsageEvents([
        {
          id: "usage-1",
          created_at: "2026-06-24T09:00:00+08:00",
          provider: "openai-compatible",
          model: "embedding-v4",
          operation: "embeddings",
          status: "succeeded",
          total_tokens: 9,
          cache_hit: false,
          knowledge_base_id: "kb-a",
          document_id: "doc-1",
          elapsed_seconds: 1.25,
          error_message: "",
        },
      ])
    ).toEqual([
      {
        id: "usage-1",
        createdAt: "2026-06-24T09:00:00+08:00",
        provider: "openai-compatible",
        model: "embedding-v4",
        operation: "embeddings",
        status: "succeeded",
        totalTokens: 9,
        cacheHit: false,
        knowledgeBaseId: "kb-a",
        documentId: "doc-1",
        elapsedSeconds: 1.25,
        errorMessage: "",
        eventKind: "model_call",
        stage: "",
        taskId: null,
        queryId: null,
        lifecycleOperationId: null,
        correlationId: null,
        parentEventId: null,
        attempt: null,
        attributionMethod: null,
      },
    ]);
  });

  it("requests persisted model usage events with date and filters", async () => {
    const requestedUrls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        requestedUrls.push(url);
        return new Response(JSON.stringify([]), { status: 200 });
      })
    );

    await expect(
      getUsageEvents("http://example.test", {
        date: "2026-06-24",
        knowledgeBaseId: "kb-a",
        operation: "query",
        limit: 50,
      })
    ).resolves.toEqual([]);
    expect(requestedUrls).toEqual([
      "http://example.test/v1/model-usage/events?date=2026-06-24&knowledge_base_id=kb-a&operation=query&limit=50",
    ]);
  });

  it("normalizes paged operation events without inventing nullable attribution", () => {
    expect(
      normalizeOperationEventsPage({
        items: [
          {
            id: "event-1",
            created_at: "2026-07-17T09:00:00+08:00",
            event_kind: "retry",
            stage: "index_submit",
            provider: "product",
            model: "process",
            operation: "confirm_index",
            status: "failed",
            total_tokens: 0,
            task_id: "task-1",
            query_id: null,
            correlation_id: "corr-1",
            parent_event_id: "event-0",
            attempt: 2,
            attribution_method: "explicit",
          },
        ],
        total: 7,
        limit: 1,
        offset: 2,
      })
    ).toMatchObject({
      total: 7,
      limit: 1,
      offset: 2,
      items: [
        {
          id: "event-1",
          eventKind: "retry",
          stage: "index_submit",
          taskId: "task-1",
          queryId: null,
          correlationId: "corr-1",
          parentEventId: "event-0",
          attempt: 2,
          attributionMethod: "explicit",
        },
      ],
    });
  });

  it("encodes operation filters for pages trends and csv export", async () => {
    const requestedUrls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        requestedUrls.push(url);
        if (url.includes("/trends")) {
          return new Response(JSON.stringify({ bucket: "hour", items: [] }), { status: 200 });
        }
        return new Response(JSON.stringify({ items: [], total: 0, limit: 25, offset: 25 }), { status: 200 });
      })
    );
    const filters = {
      dateFrom: "2026-07-16",
      dateTo: "2026-07-17",
      knowledgeBaseId: "kb-a",
      documentId: "doc-a",
      operation: "answer",
      stage: "answer",
      eventKind: "model_call",
      provider: "lightrag",
      model: "hunyuan",
      status: "succeeded",
      attributionMethod: "explicit",
      correlationId: "corr-a",
      limit: 25,
      offset: 25,
    };

    await getOperationEvents("http://example.test", filters);
    await getOperationEventTrends("http://example.test", filters, "hour");
    const exportUrl = operationEventsExportUrl("http://example.test", filters);

    expect(requestedUrls[0]).toContain("/v1/operation-events?");
    expect(requestedUrls[0]).toContain("date_from=2026-07-16");
    expect(requestedUrls[0]).toContain("correlation_id=corr-a");
    expect(requestedUrls[0]).toContain("offset=25");
    expect(requestedUrls[1]).toContain("/v1/operation-events/trends?");
    expect(requestedUrls[1]).toContain("bucket=hour");
    expect(exportUrl).toContain("/v1/operation-events/export.csv?");
    expect(exportUrl).not.toContain("limit=");
    expect(exportUrl).not.toContain("offset=");
  });
});
