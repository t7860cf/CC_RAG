import { afterEach, describe, expect, it, vi } from "vitest";
import {
  deleteDocument,
  getDocumentChunks,
  getDocumentSummary,
  listDocumentsPage,
  reindexDocument,
  retryLifecycleOperation,
} from "./documents";

describe("documents api", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("requests the full chunk list by default for document detail views", async () => {
    const requestedUrls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        requestedUrls.push(url);
        return new Response(JSON.stringify([]), { status: 200 });
      })
    );

    await expect(getDocumentChunks("kb-a", "doc-1", "", undefined, "http://example.test")).resolves.toEqual([]);

    expect(requestedUrls).toEqual([
      "http://example.test/v1/knowledge-bases/kb-a/documents/doc-1/chunks?q=&limit=1000&offset=0",
    ]);
  });

  it("uses paged document and lifecycle endpoints", async () => {
    const requests: Array<{ url: string; method: string }> = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        requests.push({ url, method: init?.method || "GET" });
        return new Response(JSON.stringify({ items: [], total: 0 }), { status: 200 });
      })
    );

    await listDocumentsPage("kb-a", 50, 100, "http://example.test");
    await getDocumentSummary("kb-a", "http://example.test");
    await reindexDocument("kb-a", "doc-1", "http://example.test");
    await deleteDocument("kb-a", "doc-1", "http://example.test");
    await retryLifecycleOperation("kb-a", "op-1", "http://example.test");

    expect(requests).toEqual([
      { url: "http://example.test/v1/knowledge-bases/kb-a/documents/page?limit=50&offset=100", method: "GET" },
      { url: "http://example.test/v1/knowledge-bases/kb-a/document-summary", method: "GET" },
      { url: "http://example.test/v1/knowledge-bases/kb-a/documents/doc-1/reindex", method: "POST" },
      { url: "http://example.test/v1/knowledge-bases/kb-a/documents/doc-1", method: "DELETE" },
      { url: "http://example.test/v1/knowledge-bases/kb-a/lifecycle-operations/op-1/retry", method: "POST" },
    ]);
  });
});
