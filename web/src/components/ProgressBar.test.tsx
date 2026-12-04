import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ProgressBar } from "./ProgressBar";

describe("ProgressBar", () => {
  it("shows done of total tasks", () => {
    render(<ProgressBar done={3} total={8} />);
    const bar = screen.getByRole("progressbar");
    expect(bar).toHaveAttribute("aria-valuenow", "3");
    expect(bar).toHaveAttribute("aria-valuemax", "8");
    expect(screen.getByText("3 de 8 tarefas")).toBeInTheDocument();
  });

  it("is indeterminate when the total is unknown", () => {
    render(<ProgressBar done={0} total={null} />);
    const bar = screen.getByRole("progressbar");
    expect(bar).toHaveAttribute("aria-busy", "true");
    expect(bar).not.toHaveAttribute("aria-valuenow");
    expect(screen.getByText("calculando etapas")).toBeInTheDocument();
  });

  it("explains the method", () => {
    render(<ProgressBar done={1} total={2} />);
    expect(screen.getByRole("progressbar")).toHaveAttribute(
      "title",
      expect.stringContaining("sem ponderação"),
    );
  });
});
