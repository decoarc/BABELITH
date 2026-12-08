import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fakeApi, jobItem, renderAt } from "../test/fakeApi";
import { Dashboard } from "./Dashboard";

afterEach(() => vi.unstubAllGlobals());

function api(worker: Record<string, unknown>) {
  return fakeApi({
    "GET /worker": { status: "running", pid: 42, suspended_reason: null, last_exit_code: null, ...worker },
    "GET /system/summary": {
      jobs_by_state: { running: 1, failed: 2, queued: 3 },
      media_count: 12, media_hours: 7.5, workspace_bytes: 5 * 1024 ** 3, quota_bytes: 10 * 1024 ** 3,
      open_issues: { blocker: 1, warning: 4 },
    },
    "GET /jobs": { items: [jobItem("recent", "running")], next_cursor: null },
    "GET /system/doctor": {
      overall: "WARN", created_at: "2026-12-04T10:00:00Z",
      checks: [
        { id: "ffmpeg", status: "PASS", message: "ffmpeg 7", code: null },
        { id: "gpu", status: "WARN", message: "driver antigo", code: "GPU_DRIVER" },
      ],
    },
  });
}

describe("Dashboard", () => {
  it("says the queue is suspended by quota", async () => {
    api({ suspended_reason: "quota" });
    renderAt("/", "/", <Dashboard />);
    expect(await screen.findByText("Fila suspensa: quota do workspace excedida")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /rodar limpeza/i })).toBeDisabled();
  });

  it("links job counts to the filtered queue and lists doctor warnings", async () => {
    api({});
    renderAt("/", "/", <Dashboard />);
    const failed = await screen.findByRole("link", { name: /Falhou/ });
    expect(failed).toHaveAttribute("href", "/fila?state=failed");
    expect(await screen.findByText("driver antigo")).toBeInTheDocument();
    expect(screen.queryByText("ffmpeg 7")).toBeNull();
  });

  it("opens a recent video directly from the panel", async () => {
    api({});
    renderAt("/", "/", <Dashboard />);
    const recent = await screen.findByRole("link", { name: /Aula recent/ });
    expect(recent).toHaveAttribute("href", "/fila/recent");
    expect(screen.getByRole("link", { name: "Nova tradução" })).toHaveAttribute("href", "/novo");
  });

  it("says the queue waits for a stopped worker and offers to start it", async () => {
    api({ status: "stopped", pid: null });
    renderAt("/", "/", <Dashboard />);
    expect(await screen.findByText(/3 trabalhos esperam o processamento/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Iniciar processamento" })).toBeEnabled();
  });

  it("does not repeat the worker state when nothing waits", async () => {
    api({});
    renderAt("/", "/", <Dashboard />);
    await screen.findByRole("link", { name: /Falhou/ });
    expect(screen.queryByText(/esperam o processamento/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Iniciar processamento" })).toBeNull();
  });
});
