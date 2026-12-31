import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";
import { useState } from "react";
import { TOAST_TIMEOUT_MS } from "../../limits";
import { Button } from "./Button";
import { CrossIcon } from "./icons";
import { InlineError } from "./InlineError";
import { LiveRegionProvider, useAnnounce } from "./LiveRegion";
import { RefreshStatus } from "./RefreshStatus";
import { ServiceUnavailable } from "./ServiceUnavailable";
import { Skeleton } from "./Skeleton";
import { ProgressBar } from "./ProgressBar";
import { StatusBadge } from "./StatusBadge";
import { Tabs } from "./Tabs";
import { ToastProvider, useToast } from "./Toast";

afterEach(() => {
  vi.useRealTimers();
});

describe("Button", () => {
  test("defaults to type=button and keeps its label while busy", () => {
    render(
      <Button variant="primary" busy>
        Upload file
      </Button>,
    );
    const b = screen.getByRole("button", { name: "Upload file" });
    expect(b).toHaveAttribute("type", "button");
    expect(b).toHaveAttribute("aria-busy", "true");
  });

  test("U4 icon-only ghost size exposes its aria-label; the default size is unchanged", () => {
    render(
      <>
        <Button variant="ghost" size="icon" aria-label="Close">
          <CrossIcon />
        </Button>
        <Button variant="ghost">Show more</Button>
      </>,
    );
    const icon = screen.getByRole("button", { name: "Close" });
    expect(icon.className).toMatch(/icon/);
    expect(icon.className).toMatch(/ghost/);
    expect(screen.getByRole("button", { name: "Show more" }).className).not.toMatch(/icon/);
    // @ts-expect-error an icon-only button must have an aria-label
    void (<Button size="icon">x</Button>);
  });
});

describe("StatusBadge", () => {
  test.each([
    ["queued", "Queued"],
    ["uploading", "Uploading"],
    ["processing", "Processing"],
    ["indexed", "Indexed"],
    ["failed", "Failed"],
  ] as const)("%s shows an icon and the text %s, never color alone", (status, label) => {
    const { container } = render(<StatusBadge status={status} />);
    expect(screen.getByText(label)).toBeInTheDocument();
    const icon = container.querySelector("svg");
    expect(icon, "every badge has an icon").not.toBeNull();
    expect(icon).toHaveAttribute("aria-hidden", "true");
  });

  // B1 (eval-ui-recipes A2): the eval kinds, icon plus text, label prop for the dynamic ones.
  test.each([
    ["reachable", undefined, "Reachable", "success"],
    ["unreachable", undefined, "Unreachable", "error"],
    ["not-configured", undefined, "Not configured", "neutral"],
    ["run-queued", undefined, "Queued", "info"],
    ["run-queued", "Queued #2", "Queued #2", "info"],
    ["running", undefined, "Running", "info"],
    ["golden-old", "Golden v0 · old", "Golden v0 · old", "info"],
    // U1 (eval-ui-run-control PD18): run outcomes. Run FAILED reuses the document "failed" kind.
    ["complete", undefined, "Complete", "success"],
    ["incomplete", undefined, "Incomplete", "error"],
  ] as const)("B1 %s (label %s) shows an icon and %s with tone %s", (status, label, text, tone) => {
    const { container } = render(<StatusBadge status={status} label={label} />);
    const badge = screen.getByText(text);
    expect(badge.className).toContain(tone);
    const icon = container.querySelector("svg");
    expect(icon, "every badge has an icon").not.toBeNull();
    expect(icon).toHaveAttribute("aria-hidden", "true");
  });
});

describe("Skeleton", () => {
  test("is hidden from assistive tech", () => {
    const { container } = render(<Skeleton />);
    expect(container.firstChild).toHaveAttribute("aria-hidden", "true");
  });
});

describe("InlineError", () => {
  test("is an alert with an id for aria-describedby", () => {
    render(<InlineError id="q-err">Question is empty.</InlineError>);
    expect(screen.getByRole("alert")).toHaveAttribute("id", "q-err");
    expect(screen.getByRole("alert")).toHaveTextContent("Question is empty.");
  });
});

function ToastButtons() {
  const toast = useToast();
  return (
    <>
      <button onClick={() => toast({ kind: "success", message: "copied" })}>ok</button>
      <button onClick={() => toast({ kind: "error", message: "it failed" })}>bad</button>
    </>
  );
}

describe("Toast", () => {
  test(`a non-error toast is a status and hides after ${TOAST_TIMEOUT_MS} ms`, async () => {
    vi.useFakeTimers();
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(
      <ToastProvider>
        <ToastButtons />
      </ToastProvider>,
    );
    await user.click(screen.getByRole("button", { name: "ok" }));
    expect(screen.getByRole("status")).toHaveTextContent("copied");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(TOAST_TIMEOUT_MS - 1);
    });
    expect(screen.queryByText("copied")).toBeInTheDocument();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1);
    });
    expect(screen.queryByText("copied")).not.toBeInTheDocument();
  });

  test("an error toast is an alert and stays until dismissed", async () => {
    vi.useFakeTimers();
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(
      <ToastProvider>
        <ToastButtons />
      </ToastProvider>,
    );
    await user.click(screen.getByRole("button", { name: "bad" }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(TOAST_TIMEOUT_MS * 3);
    });
    expect(screen.getByRole("alert")).toHaveTextContent("it failed");
    await user.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByText("it failed")).not.toBeInTheDocument();
  });
});

function Announcer({ text }: { text: string }) {
  const announce = useAnnounce();
  return <button onClick={() => announce(text)}>say</button>;
}

describe("LiveRegion", () => {
  test("one polite status region announces the text, again when repeated", async () => {
    const user = userEvent.setup();
    render(
      <LiveRegionProvider>
        <Announcer text="Answer ready, 3 sources" />
      </LiveRegionProvider>,
    );
    const region = screen.getByRole("status");
    expect(region).toHaveAttribute("aria-live", "polite");
    await user.click(screen.getByRole("button", { name: "say" }));
    expect(region).toHaveTextContent(/^Answer ready, 3 sources$/);
    const first = region.firstElementChild;
    await user.click(screen.getByRole("button", { name: "say" }));
    expect(region.firstElementChild, "a repeat must replace the node so it is read again").not.toBe(first);
  });
});

describe("Tabs (T2)", () => {
  const tabs = [
    { id: "ask", label: "Ask" },
    { id: "eval", label: "Evaluation" },
    { id: "third", label: "Third" },
  ];

  function Harness({ onSelect }: { onSelect?: (id: string) => void }) {
    const [selected, setSelected] = useState("ask");
    return (
      <Tabs
        label="Views"
        tabs={tabs}
        selected={selected}
        onSelect={(id) => {
          onSelect?.(id);
          setSelected(id);
        }}
      />
    );
  }

  test("a labelled tablist; the selected tab is the only tab stop and controls its panel", () => {
    render(<Harness />);
    expect(screen.getByRole("tablist", { name: "Views" })).toBeInTheDocument();
    const ask = screen.getByRole("tab", { name: "Ask" });
    const ev = screen.getByRole("tab", { name: "Evaluation" });
    expect(ask).toHaveAttribute("aria-selected", "true");
    expect(ev).toHaveAttribute("aria-selected", "false");
    expect(ask).toHaveAttribute("tabindex", "0");
    expect(ev).toHaveAttribute("tabindex", "-1");
    expect(ask).toHaveAttribute("id", "tab-ask");
    expect(ask).toHaveAttribute("aria-controls", "panel-ask");
    expect(ev).toHaveAttribute("aria-controls", "panel-eval");
  });

  test("Right and Left move focus and select, wrapping; Home and End jump", async () => {
    const onSelect = vi.fn();
    const user = userEvent.setup();
    render(<Harness onSelect={onSelect} />);
    await user.tab();
    expect(screen.getByRole("tab", { name: "Ask" })).toHaveFocus();

    await user.keyboard("{ArrowRight}");
    const ev = screen.getByRole("tab", { name: "Evaluation" });
    expect(ev).toHaveFocus();
    expect(ev).toHaveAttribute("aria-selected", "true");
    expect(ev).toHaveAttribute("tabindex", "0");
    expect(screen.getByRole("tab", { name: "Ask" })).toHaveAttribute("tabindex", "-1");

    await user.keyboard("{ArrowRight}{ArrowRight}");
    expect(screen.getByRole("tab", { name: "Ask" })).toHaveFocus();

    await user.keyboard("{ArrowLeft}");
    expect(screen.getByRole("tab", { name: "Third" })).toHaveFocus();
    expect(screen.getByRole("tab", { name: "Third" })).toHaveAttribute("aria-selected", "true");

    await user.keyboard("{Home}");
    expect(screen.getByRole("tab", { name: "Ask" })).toHaveFocus();
    await user.keyboard("{End}");
    expect(screen.getByRole("tab", { name: "Third" })).toHaveFocus();

    expect(onSelect.mock.calls.map(([id]) => id)).toEqual(["eval", "third", "ask", "third", "ask", "third"]);
  });

  test("a click selects; clicking the selected tab doesn't call onSelect", async () => {
    const onSelect = vi.fn();
    const user = userEvent.setup();
    render(<Harness onSelect={onSelect} />);
    await user.click(screen.getByRole("tab", { name: "Ask" }));
    expect(onSelect).not.toHaveBeenCalled();
    await user.click(screen.getByRole("tab", { name: "Evaluation" }));
    expect(onSelect).toHaveBeenCalledWith("eval");
    expect(screen.getByRole("tab", { name: "Evaluation" })).toHaveAttribute("aria-selected", "true");
  });
});

describe("ServiceUnavailable (T8)", () => {
  test("renders the design §3.3 copy with an icon, and Try again calls onRetry", async () => {
    const onRetry = vi.fn();
    const user = userEvent.setup();
    const { container } = render(<ServiceUnavailable onRetry={onRetry} />);
    expect(screen.getByText("Evaluation service unavailable")).toBeInTheDocument();
    expect(screen.getByText("Center can't reach analytics. The Ask tab still works.")).toBeInTheDocument();
    expect(container.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
    const retry = screen.getByRole("button", { name: "Try again" });
    expect(retry).not.toHaveAttribute("aria-busy");
    await user.click(retry);
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  test("Try again is busy while retrying", () => {
    render(<ServiceUnavailable onRetry={() => {}} retrying />);
    expect(screen.getByRole("button", { name: "Try again" })).toHaveAttribute("aria-busy", "true");
  });
});

describe("RefreshStatus (T8)", () => {
  test.each([
    ["unavailable", "Can't refresh · evaluation service unavailable"],
    ["retrying", "Can't refresh · retrying"],
  ] as const)("%s reads %s with a spinner", (reason, copy) => {
    const { container } = render(<RefreshStatus reason={reason} />);
    expect(screen.getByText(copy)).toBeInTheDocument();
    expect(container.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
  });
});

describe("ProgressBar (U2, eval-ui-run-control)", () => {
  test("is a named progressbar with value, max and spoken text", () => {
    render(<ProgressBar value={9} max={14} label="Indexing progress" valueText="9 of 14 documents indexed" />);
    const bar = screen.getByRole("progressbar", { name: "Indexing progress" });
    expect(bar).toHaveAttribute("aria-valuenow", "9");
    expect(bar).toHaveAttribute("aria-valuemin", "0");
    expect(bar).toHaveAttribute("aria-valuemax", "14");
    expect(bar).toHaveAttribute("aria-valuetext", "9 of 14 documents indexed");
  });
});
