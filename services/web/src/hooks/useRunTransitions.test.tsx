import { renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, test, vi } from "vitest";
import { fromRunDetail, type RunDetail } from "../api/evalTypes";
import { LiveRegionProvider } from "../components/ui/LiveRegion";
import { wireActiveDetail } from "../test/evalFixtures";
import { useRunTransitions } from "./useRunTransitions";

const wrapper = ({ children }: { children: ReactNode }) => <LiveRegionProvider>{children}</LiveRegionProvider>;
const live = () => document.querySelector('[aria-live="polite"]')?.textContent ?? "";

describe("useRunTransitions (review round 1, LOW 5)", () => {
  test("a run that went missing in between counts as a first load: nothing announced, no onTerminal", () => {
    const onTerminal = vi.fn();
    const { rerender } = renderHook(({ run }: { run: RunDetail | undefined }) => useRunTransitions(run, onTerminal), {
      wrapper,
      initialProps: { run: fromRunDetail(wireActiveDetail({ status: "PREPARING" })) as RunDetail | undefined },
    });
    rerender({ run: undefined });
    rerender({ run: fromRunDetail(wireActiveDetail({ status: "COLLECTING" })) });
    expect(live()).toBe("");
    expect(onTerminal).not.toHaveBeenCalled();
  });
});
