import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { StatusBadge } from "./StatusBadge";

describe("StatusBadge", () => {
  it("names needs_review in words, with an icon", () => {
    const { container } = render(<StatusBadge state="needs_review" />);
    expect(screen.getByText("Precisa de revisão")).toBeInTheDocument();
    expect(container.querySelector("svg")).not.toBeNull();
  });

  it("falls back to the raw state for unknown values", () => {
    render(<StatusBadge state="mystery" />);
    expect(screen.getByText("mystery")).toBeInTheDocument();
  });
});
