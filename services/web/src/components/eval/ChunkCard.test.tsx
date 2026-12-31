import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test } from "vitest";
import type { RetrievedContext } from "../../api/evalTypes";
import { CHUNK_TEXT } from "../../test/evalFixtures";
import { ChunkCard } from "./ChunkCard";

// Spec U1, U2 (eval-ui-questions A8, PD10).

const chunk = (over: Partial<RetrievedContext> = {}): RetrievedContext => ({
  rank: 1,
  text: CHUNK_TEXT,
  docHash: "9c1e44d0a7b3f2e1",
  score: 0.71344,
  title: "kubernetes-pods.md",
  matchedSpans: [[68, 120]],
  ...over,
});

function stubSizes(scrollHeight: number, clientHeight: number) {
  Object.defineProperty(HTMLElement.prototype, "scrollHeight", { configurable: true, get: () => scrollHeight });
  Object.defineProperty(HTMLElement.prototype, "clientHeight", { configurable: true, get: () => clientHeight });
}

afterEach(() => {
  stubSizes(0, 0);
});

describe("ChunkCard", () => {
  test("U1 rank, title, 4-decimal score and one <mark> per matched segment, hidden prefix on the first only", () => {
    const { container } = render(<ChunkCard chunk={chunk({ matchedSpans: [[0, 4], [68, 120]] })} beyond={false} />);
    expect(screen.getByText("1")).toBeInTheDocument();
    const title = screen.getByText("kubernetes-pods.md");
    expect(title).toHaveAttribute("dir", "auto");
    expect(screen.getByText("0.7134")).toBeInTheDocument();
    const marks = container.querySelectorAll("mark");
    expect(marks).toHaveLength(2);
    expect(marks[0]?.textContent).toBe("matched evidence: When");
    expect(marks[0]?.querySelector(".visually-hidden")?.textContent).toBe("matched evidence: ");
    expect(marks[1]?.textContent).toBe("terminationGracePeriodSeconds, 30 seconds by default");
    expect(marks[1]?.querySelector(".visually-hidden")).toBeNull();
    expect(container.querySelector("p")?.textContent).toBe(`matched evidence: ${CHUNK_TEXT}`);
  });

  test("U1 null score, null title, both null, and a long title", () => {
    const { rerender, container } = render(<ChunkCard chunk={chunk({ score: null, title: null, matchedSpans: null })} beyond />);
    expect(screen.getByText("—")).toBeInTheDocument();
    expect(screen.getByText("9c1e44d0")).toBeInTheDocument();
    expect(container.querySelector("mark")).toBeNull();

    rerender(<ChunkCard chunk={chunk({ title: null, docHash: null })} beyond />);
    expect(screen.getByText("Untitled document")).toBeInTheDocument();

    const long = `${"a".repeat(30)}-middle-${"z".repeat(30)}.md`;
    rerender(<ChunkCard chunk={chunk({ title: long })} beyond={false} />);
    const cut = screen.getByText(/^a+…z+\.md$/);
    expect(cut.textContent).toHaveLength(48);
    expect(screen.getByText(`${long} · 9c1e44d0`)).toBeInTheDocument();
  });

  test("U2 Show more only when the text overflows; toggles aria-expanded", async () => {
    const user = userEvent.setup();
    const { unmount } = render(<ChunkCard chunk={chunk()} beyond={false} />);
    expect(screen.queryByRole("button", { name: /Show/ })).toBeNull();
    unmount();

    stubSizes(300, 120);
    render(<ChunkCard chunk={chunk()} beyond={false} />);
    const more = screen.getByRole("button", { name: "Show more" });
    expect(more).toHaveAttribute("aria-expanded", "false");
    await user.click(more);
    const less = screen.getByRole("button", { name: "Show less" });
    expect(less).toHaveAttribute("aria-expanded", "true");
    await user.click(less);
    expect(screen.getByRole("button", { name: "Show more" })).toHaveAttribute("aria-expanded", "false");
  });
});
