import { afterEach, describe, expect, it, vi } from "vitest";
import { getTraceableChunks, reparseDocumentVersion } from "./ingestion";

describe("ingestion api", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("requests the full final chunk list for source comparison", async () => {
    const requestedUrls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        requestedUrls.push(url);
        return new Response(JSON.stringify([]), { status: 200 });
      })
    );

    await expect(getTraceableChunks("kb-a", "doc-1", "http://example.test")).resolves.toEqual([]);

    expect(requestedUrls).toEqual([
      "http://example.test/v1/knowledge-bases/kb-a/documents/doc-1/chunks?limit=1000&offset=0",
    ]);
  });

  it("uses the recoverable reparse operation for an exact duplicate", async () => {
    const requests: Array<{ url: string; method: string }> = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        requests.push({ url, method: init?.method || "GET" });
        return new Response(JSON.stringify({ id: "op-1", status: "running", stage: "parsing" }), { status: 200 });
      })
    );

    await reparseDocumentVersion("kb-a", "doc-1", "http://example.test");

    expect(requests).toEqual([
      { url: "http://example.test/v1/knowledge-bases/kb-a/documents/doc-1/reparse", method: "POST" },
    ]);
  });
});
