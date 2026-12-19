import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { WishTable } from "./reality.jsx";

afterEach(cleanup);

const line = (over) => ({
  id: 1, wish: "Fresh flower mandap", item_id: "mandap_fresh_flower", tag: "must", override: null,
  needs_quote: false, expected: 360000, low: 320000, high: 400000, seen_times: 3, plan: "kept", change: null, can: [],
  ...over,
});

test("must-have rows are locked; wants can be swapped but not dropped", () => {
  const onAdjust = vi.fn();
  render(
    <WishTable
      onAdjust={onAdjust}
      lines={[
        line({}),
        line({ id: 2, wish: "Live band for the sangeet", item_id: "live_band", tag: "want", can: ["swap"],
               plan: "swapped", change: { to_name: "DJ + dhol for Sangeet" } }),
      ]}
    />,
  );
  const must = screen.getByRole("group", { name: "Choice for Fresh flower mandap" });
  within(must).getAllByRole("button").forEach((b) => expect(b.disabled).toBe(true));
  expect(screen.getByRole("img", { name: "locked" })).toBeTruthy(); // lock icon only on the must-have row
  expect(screen.getAllByRole("img", { name: "locked" })).toHaveLength(1);

  const want = screen.getByRole("group", { name: "Choice for Live band for the sangeet" });
  expect(within(want).getByRole("button", { name: "Drop" }).disabled).toBe(true);
  expect(within(want).getByRole("button", { name: "Swap" }).getAttribute("aria-pressed")).toBe("true");
  fireEvent.click(within(want).getByRole("button", { name: "Keep" }));
  expect(onAdjust).toHaveBeenCalledWith("live_band", "keep");
});
