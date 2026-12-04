import { screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fakeApi, renderAt } from "../test/fakeApi";
import { CourseDetail } from "./CourseDetail";

afterEach(() => vi.unstubAllGlobals());

describe("CourseDetail", () => {
  it("counts lessons in correct Portuguese and never calls a paused job in progress", async () => {
    fakeApi({
      "GET /courses/c1": {
        id: "c1", title: "Pintura 明", total_duration_ms: 60_000, problems: [], rows: [],
        counts: { ready: 1, review: 0, failed: 0, cancelled: 0, active: 2, no_job: 0 },
      },
    });
    renderAt("/biblioteca/c1", "/biblioteca/:courseId", <CourseDetail />);
    expect(await screen.findByText("1 pronta")).toBeInTheDocument();
    expect(screen.getByText("2 pendentes")).toBeInTheDocument();
    expect(screen.queryByText(/em andamento/)).toBeNull();
  });
});
