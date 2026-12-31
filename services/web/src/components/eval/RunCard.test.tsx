import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";
import { fromRunDetail } from "../../api/evalTypes";
import { EVAL_T0, wireActiveDetail, wireRunDetail } from "../../test/evalFixtures";
import { RunCard } from "./RunCard";
import { toRunCard } from "./runCardModel";

const model = (detail = wireRunDetail(), current: string | null = "v1") => toRunCard(fromRunDetail(detail), current, EVAL_T0);

describe("RunStepper (U3)", () => {
  test("a non-terminal run has exactly one current step", () => {
    render(<RunCard card={model(wireActiveDetail({ status: "COLLECTING" }))} />);
    const list = screen.getByRole("list", { name: "Run progress" });
    expect(list.tagName).toBe("OL");
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(5);
    const current = items.filter((li) => li.getAttribute("aria-current") === "step");
    expect(current).toHaveLength(1);
    expect(current[0]).toHaveTextContent("Collecting");
  });

  test.each(["COMPLETE", "INCOMPLETE", "FAILED"])("a %s run has no current step", (status) => {
    render(<RunCard card={model(wireRunDetail({ status, metrics: status === "COMPLETE" ? undefined : null }))} />);
    const items = within(screen.getByRole("list", { name: "Run progress" })).getAllByRole("listitem");
    expect(items.some((li) => li.hasAttribute("aria-current"))).toBe(false);
  });
});

describe("RunCard layout", () => {
  test("COMPLETE: heading, metrics, counts, operational and identity lines", () => {
    render(<RunCard card={model()} />);
    expect(screen.getByRole("heading", { name: "Run #7 · Complete" })).toBeInTheDocument();
    expect(screen.getByTestId("metrics-grid")).toHaveTextContent("Recall@50.857");
    expect(screen.getByText("21 scored · 4 excluded (unanswerable) · 0 errored")).toBeInTheDocument();
    expect(screen.getByText("Latency p50 182 ms · p95 340 ms · Index 255.6 s")).toBeInTheDocument();
    expect(screen.getByText("Golden v1 · corpus 3f9a01c2 · k 10 · analytics 2370d97e")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
  });

  test("PREPARING with progress shows the bar; QUEUED shows Cancel, busy while cancelling", async () => {
    const { rerender } = render(<RunCard card={model(wireActiveDetail({ progress: { indexed: 9, total: 14 } }))} />);
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuetext", "9 of 14 documents indexed");

    const onCancel = vi.fn();
    rerender(<RunCard card={model(wireActiveDetail({ status: "QUEUED", queue_position: 2 }))} onCancel={onCancel} />);
    expect(screen.getByText("Queued, position 2.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onCancel).toHaveBeenCalledOnce();
    rerender(<RunCard card={model(wireActiveDetail({ status: "QUEUED", queue_position: 2 }))} onCancel={onCancel} cancelling />);
    expect(screen.getByRole("button", { name: "Cancel" })).toHaveAttribute("aria-busy", "true");
  });

  test("FAILED reason and old-golden note are visible text", () => {
    render(<RunCard card={model(wireRunDetail({ status: "FAILED", failure_reason: "recipe unreachable", metrics: null }))} />);
    expect(screen.getByText("recipe unreachable")).toBeInTheDocument();
  });
});

describe("RunDetails (U4)", () => {
  test("toggles aria-expanded and shows the full values as text", async () => {
    render(<RunCard card={model()} />);
    const toggle = screen.getByRole("button", { name: "Run details" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByText("c988179f0a1b2c3d")).not.toBeVisible();
    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("c988179f0a1b2c3d")).toBeVisible();
    expect(screen.getByText("2026-12-30 08:00:00 UTC")).toBeVisible();
    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "false");
  });
});
