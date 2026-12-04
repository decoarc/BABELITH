/** Thin fetch wrapper for /api/v1: same-origin cookie, mutation header, error envelope. */
import { t } from "../i18n/pt-BR";

export const API_BASE = "/api/v1";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId: string | null;
  readonly details: Record<string, unknown>;

  constructor(
    status: number,
    code: string,
    message: string,
    requestId: string | null,
    details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
    this.details = details;
  }
}

type Listener = () => void;
const sessionListeners = new Set<Listener>();

export function onSessionLost(fn: Listener): () => void {
  sessionListeners.add(fn);
  return () => sessionListeners.delete(fn);
}

export function emitSessionLost(): void {
  for (const fn of sessionListeners) fn();
}

export type Query = Record<string, string | number | boolean | null | undefined>;

function url(path: string, query?: Query): string {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(query ?? {})) {
    if (v !== undefined && v !== null && v !== "") qs.append(k, String(v));
  }
  const s = qs.toString();
  return `${API_BASE}${path}${s ? `?${s}` : ""}`;
}

async function request<T>(method: string, path: string, body?: unknown, query?: Query): Promise<T> {
  const headers = new Headers({ Accept: "application/json" });
  const mutation = method !== "GET";
  if (mutation) headers.set("X-Babelith", "1");
  if (body !== undefined) headers.set("Content-Type", "application/json");
  let res: Response;
  try {
    res = await fetch(url(path, query), {
      method,
      headers,
      credentials: "same-origin",
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "NETWORK", t.error.network, null);
  }
  const requestId = res.headers.get("X-Request-ID");
  if (res.status === 204) return undefined as T;
  const data: unknown = await res.json().catch(() => null);
  if (!res.ok) {
    const env = (data ?? {}) as Partial<{
      code: string;
      message: string;
      request_id: string;
      details: Record<string, unknown>;
    }>;
    if (res.status === 401) emitSessionLost();
    throw new ApiError(
      res.status,
      env.code ?? `HTTP_${res.status}`,
      env.message ?? res.statusText,
      env.request_id ?? requestId,
      env.details ?? {},
    );
  }
  return data as T;
}

export const api = {
  get: <T>(path: string, query?: Query) => request<T>("GET", path, undefined, query),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body),
  del: <T>(path: string) => request<T>("DELETE", path),
};
