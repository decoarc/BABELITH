import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter, Route, Routes } from "react-router";
import { vi } from "vitest";

type Handler = unknown | ((body: unknown, url: URL) => unknown);
export type Call = { method: string; path: string; body: unknown };

/** A fetch double keyed by "METHOD /path" (path relative to /api/v1, no query). */
export function fakeApi(routes: Record<string, Handler>) {
  const calls: Call[] = [];
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://127.0.0.1:8765");
    const method = init?.method ?? "GET";
    const path = url.pathname.replace(/^\/api\/v1/, "");
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ method, path, body });
    const key = `${method} ${path}`;
    if (!(key in routes)) {
      return new Response(JSON.stringify({ code: "NOT_FOUND", message: key, details: {}, request_id: "t" }), {
        status: 404,
        headers: { "Content-Type": "application/json" },
      });
    }
    const h = routes[key];
    const data = typeof h === "function" ? (h as (b: unknown, u: URL) => unknown)(body, url) : h;
    return new Response(JSON.stringify(data ?? {}), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  });
  vi.stubGlobal("fetch", fetch);
  return calls;
}

export function renderAt(path: string, pattern: string, page: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path={pattern} element={page} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

export function jobItem(id: string, state: string, extra: Record<string, unknown> = {}) {
  return {
    id,
    state,
    desired_state: "active",
    media_id: `m_${id}`,
    media_name: `Aula ${id} 明.mp4`,
    course_id: "c1",
    mode: "subtitles",
    profile: "balanced",
    source_locale: "zh-CN",
    target_locale: "pt-BR",
    priority: 0,
    progress: { done: 2, total: 5 },
    last_error_code: null,
    created_at: "2026-12-04T10:00:00Z",
    ...extra,
  };
}
