import { describe, expect, it } from "vitest";
import { numericSeriesKeys } from "./ReportsPage";

describe("numericSeriesKeys", () => {
  it("selects chartable numeric measures and omits labels", () => {
    expect(numericSeriesKeys([{ period: "2026-01", hires: 2, exits: 1, label: "Jan" }])).toEqual(["hires", "exits"]);
  });

  it("does not select a field when its series values are not numeric", () => {
    expect(numericSeriesKeys([{ cycle: "Annual", rating: "4.2", reviews: 3 }])).toEqual(["reviews"]);
    expect(numericSeriesKeys([])).toEqual([]);
  });
});
