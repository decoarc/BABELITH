import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { FolderBrowser } from "../components/FolderBrowser";
import { RootManager } from "../components/RootManager";
import { fakeApi, renderAt } from "../test/fakeApi";
import { Library } from "./Library";

afterEach(() => vi.unstubAllGlobals());

describe("Library", () => {
  it("shows the API message when a root is refused", async () => {
    fakeApi({ "GET /import-roots": [] });
    // a 400 envelope: override fetch for the POST only
    const original = globalThis.fetch;
    vi.stubGlobal("fetch", async (input: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method === "POST") {
        return new Response(
          JSON.stringify({ code: "BAD_ROOT", message: "a pasta não existe", details: {}, request_id: "r1" }),
          { status: 400, headers: { "Content-Type": "application/json" } },
        );
      }
      return original(input, init);
    });
    renderAt("/biblioteca", "/biblioteca", <RootManager selected={null} onSelect={() => {}} />);
    fireEvent.change(await screen.findByLabelText("Caminho da pasta"), { target: { value: "D:\\Cursos\\não existe" } });
    fireEvent.click(screen.getByRole("button", { name: "Autorizar pasta" }));
    expect(await screen.findByText("a pasta não existe")).toBeInTheDocument();
  });

  it("marks a missing root", async () => {
    fakeApi({ "GET /import-roots": [{ index: 0, path: "E:\\Cursos 明", exists: false }] });
    renderAt("/biblioteca", "/biblioteca", <RootManager selected={null} onSelect={() => {}} />);
    expect(await screen.findByText("pasta não encontrada")).toBeInTheDocument();
  });

  it("authorizes a folder chosen in Explorer", async () => {
    const chooseFolder = vi.fn(async () => "D:\\Cursos\\Pintura 明");
    vi.stubGlobal("pywebview", { api: { choose_folder: chooseFolder, choose_video: vi.fn() } });
    const calls = fakeApi({
      "GET /import-roots": [],
      "POST /import-roots": [{ index: 0, path: "D:\\Cursos\\Pintura 明", exists: true }],
    });
    const onSelect = vi.fn();
    renderAt("/biblioteca", "/biblioteca", <RootManager selected={null} onSelect={onSelect} />);
    fireEvent.click(await screen.findByRole("button", { name: "Buscar pasta" }));
    await waitFor(() => expect(calls).toContainEqual({
      method: "POST", path: "/import-roots", body: { path: "D:\\Cursos\\Pintura 明" },
    }));
    expect(onSelect).toHaveBeenCalledWith(0);
  });

  it("never builds a rel with ..", async () => {
    const calls = fakeApi({
      "GET /import-roots/0/browse": (_b: unknown, url: URL) => {
        const rel = url.searchParams.get("rel") ?? "";
        return { rel, dirs: rel ? [] : ["Pintura 明"], media: rel ? [{ name: "aula 1.mp4", size: 1024 }] : [] };
      },
    });
    const onPick = vi.fn();
    renderAt("/biblioteca", "/biblioteca", <FolderBrowser rootIndex={0} onPick={onPick} />);
    fireEvent.click(await screen.findByRole("button", { name: "Pintura 明" }));
    expect(await screen.findByText("aula 1.mp4")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Pasta acima" }));
    await waitFor(() => expect(calls.filter((c) => c.path.endsWith("/browse")).length).toBeGreaterThanOrEqual(3));
    const rels = calls.map((c) => c.path).join(" ");
    expect(rels).not.toContain("..");
    expect(onPick).toHaveBeenLastCalledWith("");
  });

  it("filters courses by title on the client", async () => {
    fakeApi({
      "GET /courses": {
        items: [
          { id: "c1", title: "Pintura digital", media: 3, jobs: 1, duration_ms: 3_600_000 },
          { id: "c2", title: "Anatomia 解剖", media: 5, jobs: 0, duration_ms: 7_200_000 },
        ],
        next_cursor: null,
      },
      "GET /import-roots": [],
    });
    renderAt("/biblioteca", "/biblioteca", <Library />);
    expect(await screen.findByText("Pintura digital")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Buscar curso"), { target: { value: "解剖" } });
    expect(screen.queryByText("Pintura digital")).toBeNull();
    expect(screen.getByText("Anatomia 解剖")).toBeInTheDocument();
  });
});
