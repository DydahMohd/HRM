import { afterEach, describe, expect, it, vi } from "vitest";
import { fetchDashboardSummary } from "./dashboardApi";

const summary = {
  asOf: "2026-01-31T12:00:00Z",
  metrics: {
    totalEmployees: 24,
    activeEmployees: 20,
    employeesOnLeave: 1,
    newHires: 3,
  },
  workforceTrend: [{ period: "2026-01", headcount: 24 }],
  departmentDistribution: [{
    departmentId: "department-1",
    name: "Operations",
    employeeCount: 24,
  }],
  recentHires: [{
    id: "employee-1",
    name: "Jordan Lee",
    position: "People Partner",
    department: "Operations",
    startDate: "2026-01-15",
  }],
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("fetchDashboardSummary", () => {
  it("requests the selected period and returns a valid API payload", async () => {
    const apiRequest = vi.fn().mockResolvedValue(summary);

    await expect(fetchDashboardSummary("quarter", apiRequest)).resolves.toEqual(summary);
    expect(apiRequest).toHaveBeenCalledWith(
      "/api/v1/dashboard/summary/?period=quarter",
      expect.objectContaining({ headers: { Accept: "application/json" } }),
    );
  });

  it("rejects malformed or out-of-range API data", async () => {
    const malformed = {
      ...summary,
      metrics: { ...summary.metrics, totalEmployees: -1 },
    };
    const apiRequest = vi.fn().mockResolvedValue(malformed);

    await expect(fetchDashboardSummary("week", apiRequest)).rejects.toThrow(
      "Dashboard response has an invalid format.",
    );
  });

  it("rejects fractional headcount values", async () => {
    const malformed = {
      ...summary,
      metrics: { ...summary.metrics, totalEmployees: 24.5 },
    };
    const apiRequest = vi.fn().mockResolvedValue(malformed);

    await expect(fetchDashboardSummary("month", apiRequest)).rejects.toThrow(
      "Dashboard response has an invalid format.",
    );
  });
});
