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
