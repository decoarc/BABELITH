import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { emitSessionLost } from "./api/client";

class SilentEventSource {
  addEventListener() {}
  close() {}
}

beforeEach(() => {
  vi.stubGlobal("EventSource", SilentEventSource);
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response("{}", { status: 200, headers: { "Content-Type": "application/json" } })),
  );
});
afterEach(() => vi.unstubAllGlobals());

describe("App", () => {
  it("shows the shell with navigation", () => {
    render(<App />);
    const nav = screen.getByRole("navigation", { name: "Principal" });
    for (const name of ["Painel", "Biblioteca", "Nova tradução", "Fila"]) {
      expect(nav).toHaveTextContent(name);
    }
  });

  it("replaces everything with the NoSession screen after a 401", () => {
    render(<App />);
    act(() => emitSessionLost());
    expect(
      screen.getByText("Sessão expirada. Feche esta aba e abra o BABELITH pelo atalho."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: "Principal" })).toBeNull();
  });
});
