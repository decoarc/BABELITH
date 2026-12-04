import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fakeApi, renderAt } from "../test/fakeApi";
import { WorkerPanel } from "./WorkerPanel";

afterEach(() => vi.unstubAllGlobals());

describe("WorkerPanel", () => {
  it("names the suspension reason in Portuguese", async () => {
    fakeApi({ "GET /worker": { status: "running", pid: 7, suspended_reason: "disk", last_exit_code: null } });
    renderAt("/", "/", <WorkerPanel />);
    expect(await screen.findByText("Fila suspensa: pouco espaço em disco")).toBeInTheDocument();
    expect(screen.queryByText(/Suspenso: disk/)).toBeNull();
  });
});
