import { useQuery } from "@tanstack/react-query";
import {
  ArrowUpRight,
  BriefcaseBusiness,
  CalendarDays,
  ChevronDown,
  CircleAlert,
  UserCheck,
  UserPlus,
  UsersRound,
} from "lucide-react";
import { lazy, Suspense, useState } from "react";
import { useAuth } from "../auth/AuthContext";
import {
  fetchDashboardSummary,
  type DashboardPeriod,
} from "./dashboardApi";

const WorkforceTrendChart = lazy(() => import("./WorkforceTrendChart"));

const periodLabels: Record<DashboardPeriod, string> = {
  week: "This week",
  month: "This month",
  quarter: "This quarter",
};

const dateFormatter = new Intl.DateTimeFormat("en", {
  month: "short",
  day: "numeric",
  year: "numeric",
});

export function DashboardPage() {
  const [period, setPeriod] = useState<DashboardPeriod>("month");
  const { apiRequest } = useAuth();
  const summary = useQuery({
    queryKey: ["dashboard-summary", period],
    queryFn: ({ signal }) => fetchDashboardSummary(period, apiRequest, signal),
  });

  return (
    <div className="dashboard">
      <div className="page-heading">
        <div>
          <div className="eyebrow">PEOPLE OPERATIONS</div>
          <h1>Workforce overview</h1>
          <p className="page-subtitle">Here&apos;s what&apos;s happening across your organization.</p>
        </div>
        <label className="period-select">
          <CalendarDays size={16} />
          <select
            aria-label="Dashboard time period"
            value={period}
            onChange={(event) => setPeriod(event.target.value as DashboardPeriod)}
          >
            {Object.entries(periodLabels).map(([value, label]) => (
              <option value={value} key={value}>{label}</option>
            ))}
          </select>
          <ChevronDown size={15} className="select-chevron" />
        </label>
      </div>

      {summary.isError && (
        <div className="connection-notice" role="alert">
          <CircleAlert size={18} />
          <div>
            <strong>Dashboard data is unavailable</strong>
            <span>{summary.error instanceof Error ? summary.error.message : "Please try again."}</span>
          </div>
          <button type="button" className="text-button" onClick={() => void summary.refetch()}>
            Try again
          </button>
        </div>
      )}

      {summary.isLoading && (
        <div className="loading-banner" role="status">
          <span className="loading-dot" />
          Connecting to workforce data…
        </div>
      )}

      {summary.data && (
        <p className="as-of">
          Data as of {dateFormatter.format(new Date(summary.data.asOf))}
        </p>
      )}

      <section className="metric-grid" aria-label="Workforce metrics">
        <MetricCard
          title="Total employees"
          value={summary.data?.metrics.totalEmployees}
          icon={<UsersRound size={18} />}
          color="blue"
          change={summary.isSuccess ? "Organization total" : undefined}
        />
        <MetricCard
          title="Active employees"
          value={summary.data?.metrics.activeEmployees}
          icon={<UserCheck size={18} />}
          color="green"
          change={summary.isSuccess ? "Active status" : undefined}
        />
        <MetricCard
          title="Employees on leave"
          value={summary.data?.metrics.employeesOnLeave}
          icon={<CalendarDays size={18} />}
          color="amber"
          change={summary.isSuccess ? "Current status" : undefined}
        />
        <MetricCard
          title="New hires"
          value={summary.data?.metrics.newHires}
          icon={<UserPlus size={18} />}
          color="violet"
          change={summary.isSuccess ? `Selected ${period}` : undefined}
        />
      </section>

      <section className="content-grid">
        <article className="panel workforce-panel">
          <div className="panel-heading">
            <div>
              <h2>Workforce overview</h2>
              <p>Headcount over time</p>
            </div>
            <span className="legend"><i /> Headcount</span>
          </div>
          <div className="chart-area">
            {summary.data?.workforceTrend.length ? (
              <Suspense fallback={<div className="chart-empty">Loading chart…</div>}>
                <WorkforceTrendChart data={summary.data.workforceTrend} />
              </Suspense>
            ) : (
              <EmptyChartState loading={summary.isLoading} label="Workforce trend" />
            )}
          </div>
        </article>

        <article className="panel department-panel">
          <div className="panel-heading">
            <div>
              <h2>By department</h2>
              <p>Current workforce distribution</p>
            </div>
          </div>
          {summary.data?.departmentDistribution.length ? (
            <div className="department-list">
              {summary.data.departmentDistribution.map((department, index) => {
                const total = summary.data.metrics.activeEmployees + summary.data.metrics.employeesOnLeave;
                const percent = total > 0 ? Math.round((department.employeeCount / total) * 100) : 0;
                return (
                  <div className="department-row" key={department.departmentId}>
                    <div className="department-line">
                      <span className={`department-bullet bullet-${index % 4}`} />
                      <span className="department-name">{department.name}</span>
                      <strong>{department.employeeCount}</strong>
                    </div>
                    <div
                      className="progress-track"
                      role="progressbar"
                      aria-label={`${department.name} share`}
                      aria-valuenow={percent}
                      aria-valuemin={0}
                      aria-valuemax={100}
                    >
                      <span className={`progress-fill fill-${index % 4}`} style={{ width: `${percent}%` }} />
                    </div>
                  </div>
                );
              })}
            </div>
          ) : (
            <EmptyChartState loading={summary.isLoading} label="Department distribution" />
          )}
        </article>
      </section>

      <section className="panel hires-panel">
        <div className="panel-heading hires-heading">
          <div>
            <h2>Recent hires</h2>
            <p>Latest additions to your team</p>
          </div>
          {summary.data && (
            <span className="table-count">{summary.data.recentHires.length} people</span>
          )}
        </div>
        {summary.data?.recentHires.length ? (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>EMPLOYEE</th>
                  <th>ROLE</th>
                  <th>DEPARTMENT</th>
                  <th>START DATE</th>
                </tr>
              </thead>
              <tbody>
                {summary.data.recentHires.map((hire) => (
                  <tr key={hire.id}>
                    <td>
                      <div className="employee-cell">
                        <div className="avatar avatar-table" aria-hidden="true">
                          {hire.name.split(/\s+/).slice(0, 2).map((part) => part[0]).join("").toUpperCase()}
                        </div>
                        <strong>{hire.name}</strong>
                      </div>
                    </td>
                    <td>{hire.position}</td>
                    <td>{hire.department}</td>
                    <td>{dateFormatter.format(new Date(hire.startDate))}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="table-empty">
            {summary.isLoading ? "Loading recent hires…" : "No recent hire records to display."}
          </div>
        )}
      </section>

      <footer className="dashboard-footer">
        <span><ArrowUpRight size={14} /> API-backed dashboard</span>
        <span>Tenant and role access is enforced by the API.</span>
      </footer>
    </div>
  );
}

interface MetricCardProps {
  title: string;
  value?: number | string;
  icon: import("react").ReactNode;
  color: string;
  change?: string;
}

function MetricCard({ title, value, icon, color, change }: MetricCardProps) {
  return (
    <article className="metric-card">
      <div className="metric-top">
        <span className="metric-title">{title}</span>
        <span className={`metric-icon metric-${color}`}>{icon}</span>
      </div>
      <div className="metric-value">{value === undefined ? "—" : value}</div>
      <div className="metric-foot">
        {change ? <span>{change}</span> : <span>Waiting for API data</span>}
      </div>
    </article>
  );
}

function EmptyChartState({ loading, label }: { loading: boolean; label: string }) {
  return (
    <div className="chart-empty">
      <div className="empty-icon"><BriefcaseBusiness size={19} /></div>
      <strong>{loading ? "Loading data…" : `No ${label.toLowerCase()} data yet`}</strong>
      {!loading && <span>Data will appear here when available from your HR system.</span>}
    </div>
  );
}
