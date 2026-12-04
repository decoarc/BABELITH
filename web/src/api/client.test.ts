import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, onSessionLost } from "./client";

function mockFetch(status: number, body: unknown) {
  const fn = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) =>
    new Response(JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json", "X-Request-ID": "req-1" },
    }),
  );
  vi.stubGlobal("fetch", fn);
  return fn;
}

function headersOf(fn: ReturnType<typeof mockFetch>): Headers {
  return new Headers(fn.mock.calls[0]?.[1]?.headers);
}

afterEach(() => vi.unstubAllGlobals());

describe("api client", () => {
  it("sends X-Babelith only on mutations", async () => {
    const get = mockFetch(200, {});
    await api.get("/jobs");
    expect(headersOf(get).has("X-Babelith")).toBe(false);
    expect(get.mock.calls[0]?.[1]?.credentials).toBe("same-origin");

    const post = mockFetch(200, {});
    await api.post("/worker/start");
    expect(headersOf(post).get("X-Babelith")).toBe("1");
  });

  it("builds the query string and skips empty values", async () => {
    const get = mockFetch(200, {});
    await api.get("/jobs", { state: "running", cursor: undefined, limit: 50 });
    expect(String(get.mock.calls[0]?.[0])).toBe("/api/v1/jobs?state=running&limit=50");
  });

  it("raises ApiError from the error envelope", async () => {
    mockFetch(409, { code: "CONFLICT", message: "estado incompatível", details: {}, request_id: "r9" });
    await expect(api.post("/jobs/j/pause")).rejects.toMatchObject({
      status: 409,
      code: "CONFLICT",
      message: "estado incompatível",
      requestId: "r9",
    });
  });

  it("announces a lost session on 401", async () => {
    mockFetch(401, { code: "NO_SESSION", message: "sessão", details: {}, request_id: "r" });
    const seen = vi.fn();
    const off = onSessionLost(seen);
    await expect(api.get("/worker")).rejects.toBeInstanceOf(ApiError);
    expect(seen).toHaveBeenCalledOnce();
    off();
  });
});
