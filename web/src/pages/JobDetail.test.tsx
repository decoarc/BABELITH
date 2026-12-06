import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fakeApi, jobItem, renderAt } from "../test/fakeApi";
import { JobDetail } from "./JobDetail";

class SilentEventSource {
  static opened = 0;
  constructor() {
    SilentEventSource.opened += 1;
  }
  addEventListener() {}
  close() {}
}
beforeEach(() => vi.stubGlobal("EventSource", SilentEventSource));
afterEach(() => vi.unstubAllGlobals());

const job = {
  ...jobItem("j1", "needs_review"),
  issues_open: 1,
  last_error: null,
  updated_at: "2026-12-04T11:00:00Z",
  stages: [{ stage: "asr", done: 3, total: 3, running: 0, failed: 0 }],
  tasks: [
    { id: "t1", stage: "asr", unit_key: "c0", state: "succeeded", attempts: 1, engine_id: "fw", last_error: null, last_error_code: null },
  ],
};
const issue = {
  id: "i1", code: "QA_LENGTH", severity: "warning", status: "open", message: "Fala longa demais",
  unit_key: "u1", start_ms: 1000, end_ms: 4000, excerpt: null, resolution: null,
};

describe("JobDetail", () => {
  it("does not accept an issue without a reason", async () => {
    const calls = fakeApi({
      "GET /jobs/j1": job,
      "GET /jobs/j1/issues": { items: [issue], next_cursor: null },
      "GET /jobs/j1/exports": { directory: "C:/BABELITH/exports/aula", files: [] },
    });
    renderAt("/fila/j1", "/fila/:jobId", <JobDetail />);
    fireEvent.click(await screen.findByRole("button", { name: "Aceitar" }));
    const send = screen.getByRole("button", { name: "Aceitar com este motivo" });
    fireEvent.click(send);
    expect(calls.some((c) => c.path.endsWith("/accept"))).toBe(false);
    expect(screen.getByLabelText("Motivo do aceite")).toHaveAttribute("aria-invalid", "true");
    fireEvent.change(screen.getByLabelText("Motivo do aceite"), { target: { value: "termo correto" } });
    fireEvent.click(send);
    await waitFor(() =>
      expect(calls).toContainEqual({ method: "POST", path: "/jobs/j1/issues/i1/accept", body: { reason: "termo correto" } }),
    );
  });

  it("lists the exported files when the operation ends", async () => {
    let polls = 0;
    fakeApi({
      "GET /jobs/j1": { ...job, state: "completed" },
      "GET /jobs/j1/issues": { items: [], next_cursor: null },
      "GET /jobs/j1/exports": { directory: "C:/BABELITH/exports/aula", files: [] },
      "POST /jobs/j1/exports": { operation_id: "op1" },
      "GET /operations/op1": () => {
        polls += 1;
        return {
          id: "op1", kind: "export", done: 0, total: null, error: null,
          started_at: "2026-12-04T11:00:00Z",
          state: polls < 2 ? "running" : "succeeded",
          finished_at: polls < 2 ? null : "2026-12-04T11:00:05Z",
          result: polls < 2 ? null : {
            job_id: "j1", files: ["Pintura/Aula 明/pt-BR/r1/aula.pt-BR.srt"], manifest: "Pintura/Aula 明/pt-BR/r1/manifest.json",
            dropped: [], warnings: [], missing_units: 0,
          },
        };
      },
    });
    renderAt("/fila/j1", "/fila/:jobId", <JobDetail />);
    fireEvent.click(await screen.findByRole("button", { name: "Exportar" }));
    expect(await screen.findByText("Pintura/Aula 明/pt-BR/r1/aula.pt-BR.srt", {}, { timeout: 4000 })).toBeInTheDocument();
  });

  it("shows open review points before export and loads further issue pages", async () => {
    const calls = fakeApi({
      "GET /jobs/j1": job,
      "GET /jobs/j1/issues": (_body: unknown, url: URL) => url.searchParams.has("cursor")
        ? { items: [{ ...issue, id: "i2", message: "Segundo aviso" }], next_cursor: null }
        : { items: [issue], next_cursor: "next-page" },
      "GET /jobs/j1/exports": { directory: "C:/BABELITH/exports/aula", files: [] },
    });
    renderAt("/fila/j1", "/fila/:jobId", <JobDetail />);
    const exportTitle = await screen.findByText("Exportação");
    const reviewTitle = screen.getByText("Pontos de revisão");
    expect(reviewTitle.compareDocumentPosition(exportTitle) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(await screen.findByText("Fala longa demais")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Carregar mais avisos" }));
    expect(await screen.findByText("Segundo aviso")).toBeInTheDocument();
    expect(calls.filter((call) => call.path === "/jobs/j1/issues")).toHaveLength(2);
    expect(screen.queryByRole("button", { name: "Carregar mais avisos" })).toBeNull();
  });

  it("names task states and info issues in Portuguese", async () => {
    fakeApi({
      "GET /jobs/j1": job,
      "GET /jobs/j1/issues": { items: [{ ...issue, severity: "info", message: "voz sem ritmo calibrado" }], next_cursor: null },
      "GET /jobs/j1/exports": { directory: "C:/BABELITH/exports/aula", files: [] },
    });
    renderAt("/fila/j1", "/fila/:jobId", <JobDetail />);
    expect(await screen.findByRole("columnheader", { name: "Etapa" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: /concluída/ })).toBeInTheDocument();
    expect(screen.queryByText(/succeeded/)).toBeNull();
    expect(await screen.findByText(/^Informação/)).toBeInTheDocument();
  });

  it("opens no stream of its own", async () => {
    fakeApi({ "GET /jobs/j1": job, "GET /jobs/j1/issues": { items: [], next_cursor: null },
      "GET /jobs/j1/exports": { directory: "C:/BABELITH/exports/aula", files: [] } });
    const before = SilentEventSource.opened;
    renderAt("/fila/j1", "/fila/:jobId", <JobDetail />);
    await screen.findByRole("columnheader", { name: "Etapa" });
    expect(SilentEventSource.opened).toBe(before);
  });

  it("finds an existing export after reopening the job and opens its folder", async () => {
    const calls = fakeApi({
      "GET /jobs/j1": { ...job, state: "completed" },
      "GET /jobs/j1/issues": { items: [], next_cursor: null },
      "GET /jobs/j1/exports": { directory: "C:/BABELITH/exports/aula", files: ["aula.pt-BR.mkv"] },
      "POST /jobs/j1/exports/open": {},
    });
    renderAt("/fila/j1", "/fila/:jobId", <JobDetail />);
    expect(await screen.findByText("aula.pt-BR.mkv")).toBeInTheDocument();
    expect(screen.getByText("C:/BABELITH/exports/aula")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Abrir pasta" }));
    await waitFor(() => expect(calls).toContainEqual({ method: "POST", path: "/jobs/j1/exports/open", body: undefined }));
  });
});
