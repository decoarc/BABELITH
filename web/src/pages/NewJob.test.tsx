import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fakeApi, renderAt } from "../test/fakeApi";
import { NewJob } from "./NewJob";

afterEach(() => vi.unstubAllGlobals());

const profiles = [
  { name: "balanced", modes: ["subtitles", "audio", "full"], missing: [], stages: {} },
  {
    name: "quality",
    modes: [],
    missing: [{ stage: "asr", engine_id: "whisper-large", message: "runtime ausente" }],
    stages: {},
  },
];

function api(create?: unknown) {
  return fakeApi({
    "GET /profiles": profiles,
    "GET /voices": [{ id: "v1", label: "Voz PT 1", locale: "pt-BR", calibrated: true }],
    "GET /glossaries": ["pintura"],
    "GET /courses/c1": { course_id: "c1", title: "Pintura 明", rows: [], problems: [], counts: {}, total_duration_ms: 0 },
    "POST /jobs": create ?? { items: [] },
  });
}

describe("NewJob", () => {
  it("hides the voice in subtitles mode", async () => {
    api();
    renderAt("/novo?course=c1", "/novo", <NewJob />);
    await screen.findByText("Pintura 明");
    expect(screen.queryByLabelText("Voz")).toBeNull();
    fireEvent.click(screen.getByLabelText("Dublagem completa"));
    expect(await screen.findByLabelText("Voz")).toBeInTheDocument();
  });

  it("disables Criar when the profile misses an engine and names it", async () => {
    api();
    renderAt("/novo?course=c1", "/novo", <NewJob />);
    await screen.findByText("Pintura 明");
    fireEvent.change(await screen.findByLabelText("Perfil"), { target: { value: "quality" } });
    expect(screen.getByText(/whisper-large/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Criar jobs" })).toBeDisabled();
  });

  it("lists created, existing and failed lessons", async () => {
    const calls = api({
      items: [
        { media_id: "m1", status: "created", job_id: "j1", error_code: null, message: null },
        { media_id: "m2", status: "existing", job_id: "j2", error_code: null, message: null },
        { media_id: "m3", status: "failed", job_id: null, error_code: "INVALID_INPUT", message: "mídia sem áudio" },
      ],
    });
    renderAt("/novo?course=c1", "/novo", <NewJob />);
    await screen.findByText("Pintura 明");
    await waitFor(() => expect(screen.getByRole("button", { name: "Criar jobs" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "Criar jobs" }));
    expect(await screen.findByText("Criado")).toBeInTheDocument();
    expect(screen.getByText("Já existia")).toBeInTheDocument();
    expect(screen.getByText(/mídia sem áudio/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Ver na Fila" })).toHaveAttribute("href", "/fila?course=c1");
    const post = calls.find((c) => c.method === "POST");
    expect(post?.body).toMatchObject({ course_id: "c1", source_locale: "en", target_locale: "pt-BR", mode: "subtitles", profile: "balanced", voice_id: null });
  });
});

describe("NewJob voice", () => {
  it("defaults to the profile's voice, so a dub job needs no installed voice", async () => {
    const calls = fakeApi({
      "GET /profiles": profiles,
      "GET /voices": [],
      "GET /glossaries": [],
      "GET /courses/c1": { course_id: "c1", title: "Pintura 明", rows: [], problems: [], counts: {}, total_duration_ms: 0 },
      "POST /jobs": { items: [] },
    });
    renderAt("/novo?course=c1", "/novo", <NewJob />);
    await screen.findByText("Pintura 明");
    fireEvent.click(screen.getByLabelText("Dublagem completa"));
    expect(await screen.findByLabelText("Voz")).toHaveValue("");
    await waitFor(() => expect(screen.getByRole("button", { name: "Criar jobs" })).toBeEnabled());
    fireEvent.click(screen.getByRole("button", { name: "Criar jobs" }));
    await waitFor(() => expect(calls.find((c) => c.method === "POST")?.body).toMatchObject({ mode: "full", voice_id: null }));
  });
});

describe("NewJob desktop video selection", () => {
  function videoApi() {
    return fakeApi({
      "GET /profiles": profiles,
      "GET /voices": [],
      "GET /glossaries": [],
      "GET /import-roots": [],
      "POST /import-roots": [{ index: 0, path: "D:\\Cursos\\", exists: true }],
      "POST /imports/commit": { operation_id: "op1" },
      "GET /operations/op1": {
        id: "op1", kind: "import", state: "succeeded", done: 1, total: 1,
        error: null, started_at: "2026-12-05T10:00:00Z", finished_at: "2026-12-05T10:00:01Z",
        result: { course_id: null, items: [{ rel_path: "aula 明.mkv", status: "imported", media_id: "m1", error_code: null, message: null }] },
      },
      "GET /media/m1": { id: "m1", name: "aula 明.mkv", course_id: null },
      "POST /jobs": { items: [] },
    });
  }

  it("opens Explorer and imports only the chosen video before creating a job", async () => {
    vi.stubGlobal("pywebview", { api: { choose_folder: vi.fn(), choose_video: vi.fn(async () => "D:\\Cursos\\aula 明.mkv") } });
    const calls = videoApi();
    renderAt("/novo", "/novo", <NewJob />);
    fireEvent.click(await screen.findByRole("button", { name: "Buscar vídeo" }));
    expect(await screen.findByText("aula 明.mkv")).toBeInTheDocument();
    await waitFor(() => expect(calls).toContainEqual({
      method: "POST", path: "/imports/commit", body: { root_index: 0, rel: "aula 明.mkv", recursive: false },
    }));
    fireEvent.click(screen.getByLabelText("Dublagem completa"));
    fireEvent.click(screen.getByRole("button", { name: "Criar jobs" }));
    await waitFor(() => expect(calls.find((call) => call.path === "/jobs")?.body).toMatchObject({ media_id: "m1", mode: "full" }));
  });

  it("accepts a video dropped from Explorer", async () => {
    vi.stubGlobal("pywebview", { api: { choose_folder: vi.fn(), choose_video: vi.fn() } });
    const calls = videoApi();
    renderAt("/novo", "/novo", <NewJob />);
    window.dispatchEvent(new CustomEvent("babelith:video-drop", { detail: "D:\\Cursos\\aula 明.mkv" }));
    await waitFor(() => expect(calls).toContainEqual({
      method: "POST", path: "/imports/commit", body: { root_index: 0, rel: "aula 明.mkv", recursive: false },
    }));
    expect(await screen.findByRole("button", { name: "Criar jobs" })).toBeEnabled();
  });
});
