import type { ApiRequest } from "../auth/apiTypes";

export type DashboardPeriod = "week" | "month" | "quarter";

export interface DashboardSummary {
  asOf: string;
  metrics: {
    totalEmployees: number;
    activeEmployees: number;
    employeesOnLeave: number;
    newHires: number;
  };
  workforceTrend: Array<{ period: string; headcount: number }>;
  departmentDistribution: Array<{
    departmentId: string;
    name: string;
    employeeCount: number;
  }>;
  recentHires: Array<{
    id: string;
    name: string;
    position: string;
    department: string;
    startDate: string;
  }>;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isNonNegativeInteger(value: unknown): value is number {
  return (
    typeof value === "number" &&
    Number.isInteger(value) &&
    value >= 0
  );
}

function isValidDate(value: unknown): value is string {
  return typeof value === "string" && Number.isFinite(Date.parse(value));
}

function isDashboardSummary(value: unknown): value is DashboardSummary {
  if (!isRecord(value) || !isValidDate(value.asOf) || !isRecord(value.metrics)) {
    return false;
  }

  const { metrics } = value;
  if (
    !isNonNegativeInteger(metrics.totalEmployees) ||
    !isNonNegativeInteger(metrics.activeEmployees) ||
    !isNonNegativeInteger(metrics.employeesOnLeave) ||
    !isNonNegativeInteger(metrics.newHires) ||
    !Array.isArray(value.workforceTrend) ||
    !value.workforceTrend.every(
      (row) =>
        isRecord(row) &&
        typeof row.period === "string" &&
        isNonNegativeInteger(row.headcount),
    ) ||
    !Array.isArray(value.departmentDistribution) ||
    !value.departmentDistribution.every(
      (row) =>
        isRecord(row) &&
        typeof row.departmentId === "string" &&
        typeof row.name === "string" &&
        isNonNegativeInteger(row.employeeCount),
    ) ||
    !Array.isArray(value.recentHires) ||
    !value.recentHires.every(
      (hire) =>
        isRecord(hire) &&
        typeof hire.id === "string" &&
        typeof hire.name === "string" &&
        typeof hire.position === "string" &&
        typeof hire.department === "string" &&
        isValidDate(hire.startDate),
    )
  ) {
    return false;
  }

  return true;
}

export async function fetchDashboardSummary(
  period: DashboardPeriod,
  apiRequest: ApiRequest,
  signal?: AbortSignal,
): Promise<DashboardSummary> {
  const payload = await apiRequest(
    `/api/v1/dashboard/summary/?period=${encodeURIComponent(period)}`,
    {
      headers: { Accept: "application/json" },
      signal,
    },
  );
  if (!isDashboardSummary(payload)) {
    throw new Error("Dashboard response has an invalid format.");
  }

  return payload;
}
