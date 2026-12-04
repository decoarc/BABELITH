import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useLiveEvents } from "./events";

class FakeEventSource {
  static last: FakeEventSource | null = null;
  url: string;
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  private listeners = new Map<string, ((e: MessageEvent) => void)[]>();
  closed = false;
  constructor(url: string) {
    this.url = url;
    FakeEventSource.last = this;
  }
  addEventListener(type: string, fn: (e: MessageEvent) => void) {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), fn]);
  }
  emit(type: string, data: unknown) {
    for (const fn of this.listeners.get(type) ?? []) {
      fn(new MessageEvent(type, { data: JSON.stringify(data) }));
    }
  }
  close() {
    this.closed = true;
  }
}

function Probe() {
  useLiveEvents();
  return null;
}

function mount(client: QueryClient) {
  const wrap = (node: ReactNode) => (
    <QueryClientProvider client={client}>{node}</QueryClientProvider>
  );
  return render(wrap(<Probe />));
}

beforeEach(() => vi.stubGlobal("EventSource", FakeEventSource));
afterEach(() => vi.unstubAllGlobals());

describe("useLiveEvents", () => {
  it("invalidates the job's queries on a job event", () => {
    const client = new QueryClient();
    const spy = vi.spyOn(client, "invalidateQueries");
    mount(client);
    expect(FakeEventSource.last?.url).toBe("/api/v1/events");
    FakeEventSource.last?.emit("job", { id: 7, job_id: "job_1", type: "task_succeeded" });
    const keys = spy.mock.calls.map((c) => c[0]?.queryKey);
    expect(keys).toContainEqual(["job", "job_1"]);
    expect(keys).toContainEqual(["jobs"]);
    expect(keys).toContainEqual(["summary"]);
  });

  it("stores worker snapshots and reloads everything on reset", () => {
    const client = new QueryClient();
    const spy = vi.spyOn(client, "invalidateQueries");
    mount(client);
    const worker = { status: "running", pid: 10, suspended_reason: null, last_exit_code: null };
    FakeEventSource.last?.emit("worker", worker);
    expect(client.getQueryData(["worker"])).toEqual(worker);
    FakeEventSource.last?.emit("reset", {});
    expect(spy).toHaveBeenCalledWith();
  });

  it("closes the stream on unmount", () => {
    const { unmount } = mount(new QueryClient());
    const es = FakeEventSource.last;
    unmount();
    expect(es?.closed).toBe(true);
  });
});
