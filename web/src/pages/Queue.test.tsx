import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fakeApi, jobItem, renderAt } from "../test/fakeApi";
import { Queue } from "./Queue";

afterEach(() => vi.unstubAllGlobals());

const page = {
  items: [jobItem("j1", "paused"), jobItem("j2", "running"), jobItem("j3", "failed")],
  next_cursor: null,
};

function base() {
  return fakeApi({
    "GET /jobs": page,
    "GET /courses": { items: [{ id: "c1", title: "Pintura", media: 3, jobs: 3, duration_ms: 1 }], next_cursor: null },
    "POST /jobs/j2/cancel": jobItem("j2", "cancelling"),
    "POST /jobs/j1/priority": jobItem("j1", "paused", { priority: 40 }),
  });
}

async function row(name: string) {
  return (await screen.findByText(name)).closest("tr") as HTMLElement;
}

describe("Queue", () => {
  it("offers Retomar only on the paused job", async () => {
    base();
    renderAt("/fila", "/fila", <Queue />);
    expect(within(await row("Aula j1 明.mp4")).getByRole("button", { name: /Retomar/ })).toBeEnabled();
    expect(within(await row("Aula j2 明.mp4")).queryByRole("button", { name: /Retomar/ })).toBeNull();
    expect(within(await row("Aula j2 明.mp4")).queryByRole("button", { name: /Tentar de novo/ })).toBeNull();
  });

  it("shows no dead actions on a finished job", async () => {
    fakeApi({
      "GET /jobs": { items: [jobItem("j4", "completed")], next_cursor: null },
      "GET /courses": { items: [], next_cursor: null },
    });
    renderAt("/fila", "/fila", <Queue />);
    const r = await row("Aula j4 明.mp4");
    expect(within(r).queryAllByRole("button")).toEqual([]);
  });

  it("links a job with warnings directly to its review points", async () => {
    fakeApi({
      "GET /jobs": { items: [jobItem("j4", "completed_with_warnings")], next_cursor: null },
      "GET /courses": { items: [], next_cursor: null },
    });
    renderAt("/fila", "/fila", <Queue />);
    const r = await row("Aula j4 明.mp4");
    expect(within(r).getByRole("link", { name: "Ver avisos" })).toHaveAttribute("href", "/fila/j4#revisao");
  });

  it("asks before cancelling", async () => {
    const calls = base();
    renderAt("/fila", "/fila", <Queue />);
    const r = await row("Aula j2 明.mp4");
    fireEvent.click(within(r).getByRole("button", { name: "Cancelar" }));
    expect(calls.some((c) => c.path === "/jobs/j2/cancel")).toBe(false);
    fireEvent.click(within(r).getByRole("button", { name: "Confirmar cancelamento" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.path === "/jobs/j2/cancel")).toBe(true));
  });

  it("sends a new priority", async () => {
    const calls = base();
    renderAt("/fila", "/fila", <Queue />);
    const input = within(await row("Aula j1 明.mp4")).getByRole("spinbutton");
    fireEvent.change(input, { target: { value: "40" } });
    fireEvent.blur(input);
    await waitFor(() =>
      expect(calls).toContainEqual({ method: "POST", path: "/jobs/j1/priority", body: { priority: 40 } }),
    );
  });

  it("filters by state through the query string", async () => {
    const calls = base();
    renderAt("/fila?state=failed", "/fila", <Queue />);
    await screen.findByText("Aula j1 明.mp4");
    expect(screen.getByLabelText("Estado")).toHaveValue("failed");
    expect(calls.find((c) => c.path === "/jobs")).toBeDefined();
  });
});
