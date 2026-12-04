import { fireEvent, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fakeApi, renderAt } from "../test/fakeApi";
import { ImportPanel } from "./ImportPanel";

afterEach(() => vi.unstubAllGlobals());

describe("ImportPanel", () => {
  it("previews, imports and sums up the result", async () => {
    fakeApi({
      "POST /imports/preview": { items: [{ rel_path: "a 明/1.mp4", size: 10 }, { rel_path: "a 明/2.mp4", size: 10 }], total: 2 },
      "POST /imports/commit": { operation_id: "op1" },
      "GET /operations/op1": {
        id: "op1", kind: "import", state: "succeeded", done: 2, total: 2, error: null,
        started_at: "2026-12-04T10:00:00Z", finished_at: "2026-12-04T10:00:01Z",
        result: {
          course_id: "c1",
          items: [
            { rel_path: "a 明/1.mp4", status: "imported", media_id: "m1", error_code: null, message: null },
            { rel_path: "a 明/2.mp4", status: "imported", media_id: "m2", error_code: null, message: null },
          ],
        },
      },
    });
    renderAt("/biblioteca", "/biblioteca", <ImportPanel rootIndex={0} rel="a 明" />);
    fireEvent.click(screen.getByRole("button", { name: "Ver prévia" }));
    expect(await screen.findByText("2 vídeos serão importados")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Importar" }));
    expect(await screen.findByText("2 importados")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Abrir curso" })).toHaveAttribute("href", "/biblioteca/c1");
  });
});
