import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CalendarDays,
  Check,
  CircleAlert,
  Clock3,
  Download,
  FileClock,
  Pause,
  Play,
  Plus,
  Search,
  Settings2,
  Users,
  X,
} from "lucide-react";
import { useMemo, useState, type FormEvent } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { useAuth } from "../auth/AuthContext";
import { isRecordValue } from "../../lib/apiClient";

type Tab = "overview" | "mine" | "reports" | "shifts" | "holidays" | "corrections" | "rules";
type DataRow = Record<string, unknown> & { id: string };
type AttendanceRecord = DataRow & {
  employee_name?: string;
  attendance_date?: string;
  clock_in_at?: string | null;
  clock_out_at?: string | null;
  net_working_minutes?: number;
  late_minutes?: number;
  status?: string;
  breaks?: Array<{ started_at?: string; ended_at?: string | null }>;
  is_derived?: boolean;
};
type Page<T> = { count: number; results: T[] };

const tabs: Array<{ id: Tab; label: string; icon: typeof Clock3 }> = [
  { id: "overview", label: "Overview", icon: Clock3 },
  { id: "mine", label: "My attendance", icon: FileClock },
  { id: "reports", label: "Reports", icon: CalendarDays },
  { id: "shifts", label: "Shifts", icon: Settings2 },
  { id: "holidays", label: "Holidays", icon: CalendarDays },
  { id: "corrections", label: "Corrections", icon: Check },
  { id: "rules", label: "Attendance rules", icon: Settings2 },
];

function isDataRow(value: unknown): value is DataRow {
  return isRecordValue(value) && typeof value.id === "string";
}

function formatTime(value: unknown) {
  if (typeof value !== "string" || !value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" }).format(date);
}

function formatMinutes(value: unknown) {
  if (typeof value !== "number") return "—";
  return `${Math.floor(value / 60)}h ${value % 60}m`;
}

async function fetchPage<T>(apiRequest: ReturnType<typeof useAuth>["apiRequest"], path: string, signal?: AbortSignal): Promise<Page<T>> {
  const result = await apiRequest(path, { signal });
  if (!isRecordValue(result) || typeof result.count !== "number" || !Array.isArray(result.results)) {
    throw new Error("The attendance service returned an invalid paginated response.");
  }
  return { count: result.count, results: result.results as T[] };
}

async function fetchAllPages<T>(
  apiRequest: ReturnType<typeof useAuth>["apiRequest"],
  endpoint: string,
  signal?: AbortSignal,
) {
  const results: T[] = [];
  let page = 1;
  let count = 0;
  do {
    const response = await fetchPage<T>(apiRequest, `${endpoint}${endpoint.includes("?") ? "&" : "?"}page=${page}&page_size=100`, signal);
    results.push(...response.results);
    count = response.count;
    page += 1;
  } while (results.length < count);
  return results;
}

function todayString() {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
}

export function AttendancePage() {
  const { apiRequest, session } = useAuth();
  const client = useQueryClient();
  const roles = session?.user.roles ?? [];
  const canManage = roles.some((role) => ["Super Administrator", "HR Administrator", "HR Officer"].includes(role));
  const canReview = roles.some((role) => ["Super Administrator", "HR Administrator", "HR Officer", "Department Manager"].includes(role));
  const canReadDashboard = roles.some((role) => ["Super Administrator", "HR Administrator", "HR Officer", "Department Manager"].includes(role));
  const canReadSelf = roles.some((role) => ["Super Administrator", "HR Administrator", "HR Officer", "Department Manager", "Employee"].includes(role));
  const canReadAttendance = canReadSelf || canReadDashboard;
  const [tab, setTab] = useState<Tab>(canReadDashboard ? "overview" : "mine");
  const [period, setPeriod] = useState("week");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const [employeeFilter, setEmployeeFilter] = useState("");
  const [departmentFilter, setDepartmentFilter] = useState("");
  const [branchFilter, setBranchFilter] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [correctionReason, setCorrectionReason] = useState("");
  const [correctionIn, setCorrectionIn] = useState("");
  const [correctionOut, setCorrectionOut] = useState("");
  const [shiftDraft, setShiftDraft] = useState<Record<string, string>>({});
  const [editingShift, setEditingShift] = useState<string | null>(null);
  const [holidayDraft, setHolidayDraft] = useState({ name: "", date: "", description: "", recurs_annually: false });
  const [holidayBranches, setHolidayBranches] = useState<string[]>([]);
  const [editingHoliday, setEditingHoliday] = useState<string | null>(null);
  const [assignmentDraft, setAssignmentDraft] = useState({ employee: "", shift: "", effective_from: todayString() });
  const [policyDraft, setPolicyDraft] = useState<Record<string, string>>({});

  const todayQuery = useQuery({
    queryKey: ["attendance-today"],
    enabled: canReadSelf && tab === "mine",
    queryFn: async ({ signal }) => {
      const response = await apiRequest("/api/v1/attendance/today/", { signal });
      if (!isRecordValue(response)) throw new Error("The attendance service returned an invalid today record.");
      return response as AttendanceRecord;
    },
  });
  const dashboardQuery = useQuery({
    queryKey: ["attendance-dashboard", period],
    enabled: canReadDashboard,
    queryFn: async ({ signal }) => {
      const response = await apiRequest(`/api/v1/attendance/dashboard/?period=${period}`, { signal });
      if (!isRecordValue(response) || !isRecordValue(response.metrics) || !Array.isArray(response.trend)) {
        throw new Error("The attendance dashboard returned an invalid response.");
      }
      return response;
    },
  });
  const historyQuery = useQuery({
    queryKey: ["attendance-history"],
    enabled: canReadSelf && tab === "mine",
    queryFn: ({ signal }) => fetchAllPages<AttendanceRecord>(apiRequest, "/api/v1/attendance/records/", signal),
  });
  const shiftsQuery = useQuery({
    queryKey: ["attendance-shifts"],
    enabled: canManage,
    queryFn: ({ signal }) => fetchAllPages<DataRow>(apiRequest, "/api/v1/attendance/shifts/", signal),
  });
  const holidaysQuery = useQuery({
    queryKey: ["attendance-holidays"],
    enabled: canManage,
    queryFn: ({ signal }) => fetchAllPages<DataRow>(apiRequest, "/api/v1/attendance/holidays/", signal),
  });
  const assignmentsQuery = useQuery({
    queryKey: ["attendance-shift-assignments"],
    enabled: canManage && tab === "shifts",
    queryFn: ({ signal }) => fetchAllPages<DataRow>(apiRequest, "/api/v1/attendance/shift-assignments/", signal),
  });
  const correctionsQuery = useQuery({
    queryKey: ["attendance-corrections"],
    enabled: canReadAttendance,
    queryFn: ({ signal }) => fetchPage<DataRow>(apiRequest, "/api/v1/attendance/corrections/?page_size=100", signal),
  });
  const revisionsQuery = useQuery({
    queryKey: ["attendance-revisions"],
    enabled: tab === "corrections",
    queryFn: ({ signal }) => fetchAllPages<DataRow>(apiRequest, "/api/v1/attendance/revisions/", signal),
  });
  const policyQuery = useQuery({
    queryKey: ["attendance-policy"],
    enabled: canManage,
    queryFn: async ({ signal }) => {
      const response = await apiRequest("/api/v1/attendance/policy/", { signal });
      if (!isRecordValue(response)) throw new Error("The attendance policy response is invalid.");
      return response;
    },
  });
  const directoryQuery = useQuery({
    queryKey: ["attendance-directory-options"],
    enabled: canManage || tab === "reports",
    queryFn: async ({ signal }) => {
      const [employees, departments, branches] = await Promise.all([
        fetchAllPages<DataRow>(apiRequest, "/api/v1/employees/", signal),
        fetchAllPages<DataRow>(apiRequest, "/api/v1/departments/", signal),
        fetchAllPages<DataRow>(apiRequest, "/api/v1/branches/", signal),
      ]);
      return { employees, departments, branches };
    },
  });

  const reportQueryString = useMemo(() => {
    const params = new URLSearchParams();
    if (fromDate) params.set("from", fromDate);
    if (toDate) params.set("to", toDate);
    if (employeeFilter) params.set("employee", employeeFilter);
    if (departmentFilter) params.set("department", departmentFilter);
    if (branchFilter) params.set("branch", branchFilter);
    params.set("page_size", "100");
    return params.toString();
  }, [fromDate, toDate, employeeFilter, departmentFilter, branchFilter]);
  const reportQuery = useQuery({
    queryKey: ["attendance-report", reportQueryString],
    enabled: canReadDashboard && tab === "reports",
    queryFn: ({ signal }) => fetchAllPages<AttendanceRecord>(
      apiRequest,
      `/api/v1/attendance/reports/?${reportQueryString}`,
      signal,
    ),
  });

  const isClockedIn = Boolean(todayQuery.data?.clock_in_at && !todayQuery.data.clock_out_at);
  const onBreak = Boolean(todayQuery.data?.breaks?.some((item) => !item.ended_at));

  const actionMutation = useMutation({
    mutationFn: async (action: string) => apiRequest(`/api/v1/attendance/${action}/`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    }),
    onSuccess: async () => {
      setError("");
      setNotice("Attendance action recorded using server time.");
      await Promise.all([
        client.invalidateQueries({ queryKey: ["attendance-today"] }),
        client.invalidateQueries({ queryKey: ["attendance-history"] }),
        client.invalidateQueries({ queryKey: ["attendance-dashboard"] }),
      ]);
    },
    onError: (mutationError) => setError(mutationError instanceof Error ? mutationError.message : "The attendance action failed."),
  });

  async function submitCorrection(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setNotice("");
    try {
      await apiRequest("/api/v1/attendance/corrections/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          attendance_date: todayQuery.data?.attendance_date ?? todayString(),
          ...(correctionIn ? { requested_clock_in_at: new Date(correctionIn).toISOString() } : {}),
          ...(correctionOut ? { requested_clock_out_at: new Date(correctionOut).toISOString() } : {}),
          reason: correctionReason,
        }),
      });
      setCorrectionIn("");
      setCorrectionOut("");
      setCorrectionReason("");
      setNotice("Correction request submitted for review.");
      await client.invalidateQueries({ queryKey: ["attendance-corrections"] });
    } catch (submitError) {
      setError(submitError instanceof Error ? submitError.message : "The correction request could not be submitted.");
    }
  }

  async function reviewCorrection(id: string, decision: "approve" | "reject") {
    const reason = window.prompt(`Reason for ${decision === "approve" ? "approval" : "rejection"}:`);
    if (reason === null) return;
    if (!reason.trim()) {
      setError("A review reason is required.");
      return;
    }
    setError("");
    try {
      await apiRequest(`/api/v1/attendance/corrections/${encodeURIComponent(id)}/${decision}/`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ review_reason: reason.trim() }),
      });
      setNotice(`Correction ${decision === "approve" ? "approved" : "rejected"}.`);
      await Promise.all([
        client.invalidateQueries({ queryKey: ["attendance-corrections"] }),
        client.invalidateQueries({ queryKey: ["attendance-history"] }),
      ]);
    } catch (reviewError) {
      setError(reviewError instanceof Error ? reviewError.message : "The correction could not be reviewed.");
    }
  }

  async function saveShift(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const workingDays = (shiftDraft.working_days ?? "0,1,2,3,4")
      .split(",").map((value) => Number(value.trim())).filter(Number.isInteger);
    try {
      await apiRequest(`/api/v1/attendance/shifts/${editingShift ? `${encodeURIComponent(editingShift)}/` : ""}`, {
        method: editingShift ? "PATCH" : "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: shiftDraft.name,
          code: shiftDraft.code,
          kind: shiftDraft.kind || "day",
          start_time: shiftDraft.start_time,
          end_time: shiftDraft.end_time,
          break_duration_minutes: Number(shiftDraft.break_duration_minutes || 0),
          grace_period_minutes: Number(shiftDraft.grace_period_minutes || 0),
          working_days: workingDays,
          status: shiftDraft.status || "active",
        }),
      });
      setEditingShift(null);
      setShiftDraft({});
      setNotice("Shift saved.");
      await client.invalidateQueries({ queryKey: ["attendance-shifts"] });
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "The shift could not be saved.");
    }
  }

  async function endShiftAssignment(assignment: DataRow) {
    const effectiveTo = window.prompt("Last date this shift assignment is effective (YYYY-MM-DD):", todayString());
    if (effectiveTo === null) return;
    setError("");
    try {
      await apiRequest(`/api/v1/attendance/shift-assignments/${encodeURIComponent(assignment.id)}/`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ effective_to: effectiveTo }),
      });
      setNotice("Shift assignment end date saved; assignment history is retained.");
      await client.invalidateQueries({ queryKey: ["attendance-shift-assignments"] });
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "The assignment end date could not be saved.");
    }
  }

  async function saveHoliday(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    try {
      await apiRequest(`/api/v1/attendance/holidays/${editingHoliday ? `${encodeURIComponent(editingHoliday)}/` : ""}`, {
        method: editingHoliday ? "PATCH" : "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...holidayDraft, branches: holidayBranches }),
      });
      setHolidayDraft({ name: "", date: "", description: "", recurs_annually: false });
      setHolidayBranches([]);
      setEditingHoliday(null);
      setNotice(`Holiday ${editingHoliday ? "updated in" : "added to"} the organization calendar.`);
      await client.invalidateQueries({ queryKey: ["attendance-holidays"] });
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "The holiday could not be saved.");
    }
  }

  async function assignShift(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    try {
      await apiRequest("/api/v1/attendance/shift-assignments/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(assignmentDraft),
      });
      setNotice("Effective-dated shift assignment created.");
      setAssignmentDraft({ employee: "", shift: "", effective_from: todayString() });
      await client.invalidateQueries({ queryKey: ["attendance-shift-assignments"] });
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "The shift assignment could not be saved.");
    }
  }

  async function savePolicy(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    try {
      await apiRequest("/api/v1/attendance/policy/", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          official_start_time: policyDraft.official_start_time,
          official_end_time: policyDraft.official_end_time,
          grace_period_minutes: Number(policyDraft.grace_period_minutes),
          minimum_working_minutes: Number(policyDraft.minimum_working_minutes),
          overtime_threshold_minutes: Number(policyDraft.overtime_threshold_minutes),
          working_days: (policyDraft.working_days ?? "0,1,2,3,4").split(",").map((item) => Number(item.trim())),
          default_shift: policyDraft.default_shift || null,
        }),
      });
      setPolicyDraft({});
      setNotice("Attendance rules updated.");
      await client.invalidateQueries({ queryKey: ["attendance-policy"] });
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "Attendance rules could not be updated.");
    }
  }

  async function downloadCsv() {
    setError("");
    try {
      const rows = await fetchAllPages<AttendanceRecord>(apiRequest, `/api/v1/attendance/reports/?${reportQueryString}`);
      const columns = ["attendance_date", "employee_name", "employee_number", "department", "branch", "clock_in_at", "clock_out_at", "net_working_minutes", "late_minutes", "status"];
      const quote = (value: unknown) => `"${String(value ?? "").replaceAll('"', '""')}"`;
      const csv = [columns.join(","), ...rows.map((row) => columns.map((column) => quote(row[column])).join(","))].join("\r\n");
      const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = `attendance-${fromDate || "all"}-${toDate || todayString()}.csv`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (exportError) {
      setError(exportError instanceof Error ? exportError.message : "Attendance export failed.");
    }
  }

  const rows = reportQuery.data ?? [];
  const metric = isRecordValue(dashboardQuery.data?.metrics) ? dashboardQuery.data.metrics : {};

  return (
    <section className="attendance-page">
      <div className="page-heading">
        <div>
          <div className="eyebrow">PEOPLE OPERATIONS</div>
          <h1>Attendance</h1>
          <p className="page-subtitle">Clock activity, schedules, attendance trends, and correction workflows.</p>
        </div>
        <span className="attendance-timezone">{String(dashboardQuery.data?.timezone ?? "Organization time")}</span>
      </div>

      <nav className="attendance-tabs" aria-label="Attendance sections">
        {tabs.filter((item) =>
          (item.id !== "overview" || canReadDashboard)
          && (item.id !== "reports" || canReadDashboard)
          && (item.id !== "mine" || canReadSelf)
          && (item.id !== "corrections" || canReadAttendance)
          && (["shifts", "holidays", "rules"].includes(item.id) ? canManage : true)
          && (item.id !== "corrections" || canReview || roles.includes("Employee")),
        ).map(({ id, label, icon: Icon }) => (
          <button key={id} type="button" className={tab === id ? "attendance-tab is-active" : "attendance-tab"}
            aria-current={tab === id ? "page" : undefined} onClick={() => setTab(id)}>
            <Icon size={15} />{label}
          </button>
        ))}
      </nav>

      {(error || dashboardQuery.error || todayQuery.error || historyQuery.error) && (
        <div className="employee-alert employee-alert-error" role="alert">
          <CircleAlert size={15} /> {error || dashboardQuery.error?.message || todayQuery.error?.message || historyQuery.error?.message}
        </div>
      )}
      {notice && <p className="employee-alert employee-alert-success" role="status">{notice}</p>}
      {!canReadAttendance && <div className="employee-state">Your role does not have permission to access attendance data.</div>}

      {tab === "overview" && canReadDashboard && (
        <>
          <div className="attendance-period">
            <label>Trend period
              <select value={period} onChange={(event) => setPeriod(event.target.value)}>
                <option value="week">Last 7 days</option><option value="month">Last 30 days</option><option value="quarter">Last 90 days</option>
              </select>
            </label>
          </div>
          {dashboardQuery.isPending ? <div className="employee-state">Loading actual attendance data…</div> : (
            <section className="attendance-metrics" aria-label="Attendance metrics">
              <Metric title="Total employees" value={metric.total_employees} />
              <Metric title="Present today" value={metric.present_today} />
              <Metric title="Absent today" value={metric.absent_today} />
              <Metric title="Late arrivals" value={metric.late_arrivals} />
              <Metric title="On leave" value={metric.employees_on_leave} />
              <Metric title="Working remotely" value={metric.working_remotely} />
              <Metric title="Avg. working hours" value={formatMinutes(metric.average_working_minutes)} />
              <Metric title="Overtime" value={formatMinutes(metric.overtime_minutes)} />
              <Metric title="Attendance rate" value={`${String(metric.attendance_percentage ?? 0)}%`} />
            </section>
          )}
          <div className="attendance-overview-grid">
            <section className="employee-info-card attendance-chart-card">
              <div className="panel-heading"><div><h2>Attendance trend</h2><p>Employees clocked in each day</p></div></div>
              <div className="attendance-chart">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={Array.isArray(dashboardQuery.data?.trend) ? dashboardQuery.data.trend : []}>
                    <CartesianGrid stroke="#edf1f2" strokeDasharray="3 3" />
                    <XAxis dataKey="date" tick={{ fontSize: 9 }} tickFormatter={(value: string) => value.slice(5)} />
                    <YAxis allowDecimals={false} tick={{ fontSize: 9 }} />
                    <Tooltip />
                    <Line type="monotone" dataKey="clocked_in" name="Clocked in" stroke="#278b69" strokeWidth={2} dot={false} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </section>
            <section className="employee-info-card attendance-activity">
              <div className="panel-heading"><div><h2>Recent clock-ins</h2><p>Live activity from attendance records</p></div></div>
              {Array.isArray(dashboardQuery.data?.recent_clock_ins) && dashboardQuery.data.recent_clock_ins.length ? (
                dashboardQuery.data.recent_clock_ins.filter(isRecordValue).map((activity) => (
                  <div className="attendance-activity-row" key={String(activity.id)}>
                    <span className="attendance-activity-dot" />
                    <div><strong>{String(activity.employee_name ?? "Employee")}</strong>
                      <span>{formatTime(activity.clock_in_at)}{activity.department ? ` · ${String(activity.department)}` : ""}</span></div>
                    {Number(activity.late_minutes) > 0 && <small>{String(activity.late_minutes)}m late</small>}
                  </div>
                ))
              ) : <p className="attendance-empty">No clock-ins have been recorded today.</p>}
            </section>
          </div>
          <section className="employee-info-card attendance-breakdowns">
            <div className="panel-heading"><div><h2>Attendance by department</h2><p>Present compared with active headcount</p></div></div>
            {Array.isArray(dashboardQuery.data?.department_breakdown) && dashboardQuery.data.department_breakdown.filter(isRecordValue).map((item) => (
              <div className="attendance-breakdown-row" key={String(item.department_id ?? item.name)}>
                <span>{String(item.name)}</span><strong>{String(item.present ?? 0)} / {String(item.employees ?? 0)}</strong>
                <span className="attendance-breakdown-track"><i style={{ width: `${item.employees ? Math.min(100, Number(item.present) * 100 / Number(item.employees)) : 0}%` }} /></span>
              </div>
            ))}
            <h3 className="attendance-breakdown-heading">By branch</h3>
            {Array.isArray(dashboardQuery.data?.branch_breakdown) && dashboardQuery.data.branch_breakdown.filter(isRecordValue).map((item) => (
              <div className="attendance-breakdown-row" key={String(item.branch_id ?? item.name)}>
                <span>{String(item.name)}</span><strong>{String(item.present ?? 0)} / {String(item.employees ?? 0)}</strong>
                <span className="attendance-breakdown-track"><i style={{ width: `${item.employees ? Math.min(100, Number(item.present) * 100 / Number(item.employees)) : 0}%` }} /></span>
              </div>
            ))}
          </section>
        </>
      )}

      {tab === "mine" && (
        <>
          <section className="attendance-clock-panel">
            <div className="attendance-clock-copy"><span className="attendance-clock-icon"><Clock3 size={20} /></span>
              <div><h2>{isClockedIn ? (onBreak ? "Break in progress" : "You are clocked in") : "Your attendance today"}</h2>
                <p>{todayQuery.data?.clock_in_at ? `Clocked in at ${formatTime(todayQuery.data.clock_in_at)}` : `Today · ${String(todayQuery.data?.attendance_date ?? todayString())}`}</p></div></div>
            <div className="attendance-clock-actions">
              {!isClockedIn ? <button className="employee-primary-button" disabled={actionMutation.isPending}
                onClick={() => actionMutation.mutate("clock-in")}><Play size={15} /> Clock in</button> : <>
                <button className="employee-secondary-button" disabled={actionMutation.isPending}
                  onClick={() => actionMutation.mutate(onBreak ? "break-end" : "break-start")}>
                  {onBreak ? <Play size={15} /> : <Pause size={15} />}{onBreak ? "End break" : "Start break"}
                </button>
                <button className="employee-primary-button" disabled={actionMutation.isPending || onBreak}
                  onClick={() => actionMutation.mutate("clock-out")}><X size={15} /> Clock out</button>
              </>}
            </div>
          </section>
          {todayQuery.data?.status === "holiday" && <p className="attendance-note">Today is an organization holiday. Clocking remains available if you are scheduled to work.</p>}
          <section className="employee-info-card attendance-history-card">
            <div className="employee-table-heading"><div className="employee-table-heading-title"><span className="employee-table-icon"><FileClock size={16} /></span>
              <div><h2>My attendance history</h2><p>Organization-scoped attendance records</p></div></div>
              <span className="employee-count">{historyQuery.data?.length ?? 0} records</span></div>
            <AttendanceTable rows={historyQuery.data ?? []} />
          </section>
          <section className="employee-form-card attendance-correction-form">
            <div className="employee-form-card-heading"><div><h2>Request a correction</h2><p>Requests are reviewed and retained in an audit history.</p></div></div>
            <form className="organization-fields" onSubmit={(event) => void submitCorrection(event)}>
              <label className="organization-field">Correct clock-in (optional)<input type="datetime-local" value={correctionIn} onChange={(event) => setCorrectionIn(event.target.value)} /></label>
              <label className="organization-field">Correct clock-out (optional)<input type="datetime-local" value={correctionOut} onChange={(event) => setCorrectionOut(event.target.value)} /></label>
              <label className="organization-field is-wide">Reason<textarea required maxLength={500} value={correctionReason} onChange={(event) => setCorrectionReason(event.target.value)} /></label>
              <div className="organization-form-actions"><button className="employee-primary-button" type="submit">Submit correction</button></div>
            </form>
          </section>
        </>
      )}

      {tab === "reports" && (
        <section className="employee-table-card">
          <div className="employee-table-heading"><div className="employee-table-heading-title"><span className="employee-table-icon"><Search size={16} /></span>
            <div><h2>Attendance reports</h2><p>Filter authorized employee records and export the results.</p></div></div>
            <button type="button" className="employee-secondary-button" onClick={() => void downloadCsv()}><Download size={15} /> Export CSV</button></div>
          <div className="attendance-filters">
            <label>From<input type="date" value={fromDate} onChange={(event) => setFromDate(event.target.value)} /></label>
            <label>To<input type="date" value={toDate} onChange={(event) => setToDate(event.target.value)} /></label>
            <label>Employee<select value={employeeFilter} onChange={(event) => setEmployeeFilter(event.target.value)}><option value="">All authorized</option>
              {(directoryQuery.data?.employees ?? []).map((item) => <option key={item.id} value={item.id}>{String(item.first_name ?? "")} {String(item.last_name ?? "")}</option>)}</select></label>
            <label>Department<select value={departmentFilter} onChange={(event) => setDepartmentFilter(event.target.value)}><option value="">All departments</option>
              {(directoryQuery.data?.departments ?? []).map((item) => <option key={item.id} value={item.id}>{String(item.name ?? "")}</option>)}</select></label>
            <label>Branch<select value={branchFilter} onChange={(event) => setBranchFilter(event.target.value)}><option value="">All branches</option>
              {(directoryQuery.data?.branches ?? []).map((item) => <option key={item.id} value={item.id}>{String(item.name ?? "")}</option>)}</select></label>
          </div>
          {reportQuery.isError && <p className="employee-alert employee-alert-error">{reportQuery.error.message}</p>}
          <AttendanceTable rows={rows} />
        </section>
      )}

      {tab === "shifts" && canManage && (
        <section className="attendance-config-grid">
          <section className="employee-table-card">
            <div className="employee-table-heading"><div className="employee-table-heading-title"><span className="employee-table-icon"><Settings2 size={16} /></span>
              <div><h2>Shift schedules</h2><p>Day, night, rotating, and flexible shifts</p></div></div></div>
            <div className="employee-table-scroll"><table className="employee-table"><thead><tr><th>SHIFT</th><th>CODE</th><th>HOURS</th><th>TYPE</th><th>STATUS</th><th /></tr></thead>
              <tbody>{(shiftsQuery.data ?? []).map((shift) => <tr key={shift.id}><td>{String(shift.name)}</td><td>{String(shift.code)}</td>
                <td>{String(shift.start_time)}–{String(shift.end_time)}</td><td>{String(shift.kind)}</td><td>{String(shift.status)}</td>
                <td><button className="employee-view-link" type="button" onClick={() => {
                  setEditingShift(shift.id);
                  const draft = Object.fromEntries(Object.entries(shift)
                    .filter((entry): entry is [string, string | number] => typeof entry[1] === "string" || typeof entry[1] === "number")
                    .map(([key, value]) => [key, String(value)]));
                  if (Array.isArray(shift.working_days)) draft.working_days = shift.working_days.join(",");
                  setShiftDraft(draft);
                }}>Edit</button></td></tr>)}</tbody>
            </table></div>
            <div className="employee-state compact">{(shiftsQuery.data ?? []).length ? "" : "No shifts configured yet."}</div>
          </section>
          <section className="employee-form-card">
            <div className="employee-form-card-heading"><div><h2>{editingShift ? "Edit shift" : "Create shift"}</h2><p>Times use the organization time zone.</p></div></div>
            <form className="organization-fields" onSubmit={(event) => void saveShift(event)}>
              <FieldInput label="Name" value={shiftDraft.name ?? ""} onChange={(value) => setShiftDraft({ ...shiftDraft, name: value })} required />
              <FieldInput label="Code" value={shiftDraft.code ?? ""} onChange={(value) => setShiftDraft({ ...shiftDraft, code: value })} required />
              <label className="organization-field">Kind<select value={shiftDraft.kind ?? "day"} onChange={(event) => setShiftDraft({ ...shiftDraft, kind: event.target.value })}>
                {["day", "night", "rotating", "flexible"].map((kind) => <option key={kind}>{kind}</option>)}</select></label>
              <label className="organization-field">Status<select value={shiftDraft.status ?? "active"} onChange={(event) => setShiftDraft({ ...shiftDraft, status: event.target.value })}><option>active</option><option>inactive</option></select></label>
              <FieldInput label="Start time" type="time" value={shiftDraft.start_time ?? ""} onChange={(value) => setShiftDraft({ ...shiftDraft, start_time: value })} required />
              <FieldInput label="End time" type="time" value={shiftDraft.end_time ?? ""} onChange={(value) => setShiftDraft({ ...shiftDraft, end_time: value })} required />
              <FieldInput label="Break minutes" type="number" value={shiftDraft.break_duration_minutes ?? "60"} onChange={(value) => setShiftDraft({ ...shiftDraft, break_duration_minutes: value })} />
              <FieldInput label="Grace minutes" type="number" value={shiftDraft.grace_period_minutes ?? "5"} onChange={(value) => setShiftDraft({ ...shiftDraft, grace_period_minutes: value })} />
              <FieldInput label="Working days (0 Mon – 6 Sun)" value={shiftDraft.working_days ?? "0,1,2,3,4"} onChange={(value) => setShiftDraft({ ...shiftDraft, working_days: value })} />
              <div className="organization-form-actions is-wide"><button className="employee-primary-button" type="submit"><Plus size={14} /> Save shift</button>
                {editingShift && <button className="employee-secondary-button" type="button" onClick={() => { setEditingShift(null); setShiftDraft({}); }}>Cancel</button>}</div>
            </form>
          </section>
          <section className="employee-table-card attendance-assignment-card">
            <div className="employee-table-heading"><div className="employee-table-heading-title"><span className="employee-table-icon"><Users size={16} /></span>
              <div><h2>Employee shift assignments</h2><p>Effective dates preserve schedule history.</p></div></div></div>
            <form className="attendance-assignment-form" onSubmit={(event) => void assignShift(event)}>
              <label>Employee<select required value={assignmentDraft.employee} onChange={(event) => setAssignmentDraft({ ...assignmentDraft, employee: event.target.value })}><option value="">Select employee</option>
                {(directoryQuery.data?.employees ?? []).map((employee) => <option key={employee.id} value={employee.id}>{String(employee.first_name ?? "")} {String(employee.last_name ?? "")} · {String(employee.employee_number ?? "")}</option>)}</select></label>
              <label>Shift<select required value={assignmentDraft.shift} onChange={(event) => setAssignmentDraft({ ...assignmentDraft, shift: event.target.value })}><option value="">Select shift</option>
                {(shiftsQuery.data ?? []).filter((shift) => shift.status === "active").map((shift) => <option key={shift.id} value={shift.id}>{String(shift.name)}</option>)}</select></label>
              <label>Effective from<input required type="date" value={assignmentDraft.effective_from} onChange={(event) => setAssignmentDraft({ ...assignmentDraft, effective_from: event.target.value })} /></label>
              <button className="employee-primary-button" type="submit"><Plus size={14} /> Assign shift</button>
            </form>
            <div className="employee-table-scroll"><table className="employee-table"><thead><tr><th>EMPLOYEE</th><th>SHIFT</th><th>FROM</th><th>TO</th><th>ACTION</th></tr></thead>
              <tbody>{(assignmentsQuery.data ?? []).map((assignment) => <tr key={assignment.id}><td>{String(assignment.employee_name ?? "")}</td><td>{String(assignment.shift_name ?? "")}</td>
                <td>{String(assignment.effective_from ?? "")}</td><td>{String(assignment.effective_to ?? "Current")}</td><td>
                  {!assignment.effective_to && <button className="employee-view-link" type="button" onClick={() => void endShiftAssignment(assignment)}>Set end date</button>}
                </td></tr>)}</tbody></table></div>
          </section>
        </section>
      )}

      {tab === "holidays" && canManage && (
        <section className="attendance-config-grid">
          <section className="employee-table-card"><div className="employee-table-heading"><div className="employee-table-heading-title"><span className="employee-table-icon"><CalendarDays size={16} /></span>
            <div><h2>Holiday calendar</h2><p>Organization and branch holidays</p></div></div></div>
            <div className="employee-table-scroll"><table className="employee-table"><thead><tr><th>HOLIDAY</th><th>DATE</th><th>REPEATS</th><th>DESCRIPTION</th><th>ACTION</th></tr></thead>
              <tbody>{(holidaysQuery.data ?? []).map((holiday) => <tr key={holiday.id}><td>{String(holiday.name)}</td><td>{String(holiday.date)}</td>
                <td>{holiday.recurs_annually ? "Annually" : "No"}</td><td>{String(holiday.description ?? "—")}</td><td>
                  <button className="employee-view-link" type="button" onClick={() => {
                    setEditingHoliday(holiday.id);
                    setHolidayDraft({
                      name: String(holiday.name ?? ""),
                      date: String(holiday.date ?? ""),
                      description: String(holiday.description ?? ""),
                      recurs_annually: holiday.recurs_annually === true,
                    });
                    setHolidayBranches(Array.isArray(holiday.branches) ? holiday.branches.filter((item): item is string => typeof item === "string") : []);
                  }}>Edit</button>
                </td></tr>)}</tbody></table></div>
            {!(holidaysQuery.data ?? []).length && <div className="employee-state compact">No holidays configured.</div>}
          </section>
          <section className="employee-form-card"><div className="employee-form-card-heading"><div><h2>Add holiday</h2><p>Holiday status is derived; it does not create fake attendance records.</p></div></div>
            <form className="organization-fields" onSubmit={(event) => void saveHoliday(event)}>
              <FieldInput label="Holiday name" value={holidayDraft.name} onChange={(value) => setHolidayDraft({ ...holidayDraft, name: value })} required />
              <FieldInput label="Date" type="date" value={holidayDraft.date} onChange={(value) => setHolidayDraft({ ...holidayDraft, date: value })} required />
              <label className="organization-field is-wide">Description<textarea value={holidayDraft.description} onChange={(event) => setHolidayDraft({ ...holidayDraft, description: event.target.value })} /></label>
              <label className="organization-field is-wide">Applicable branches <span className="attendance-field-hint">Leave empty to apply organization-wide.</span>
                <select multiple value={holidayBranches} onChange={(event) => setHolidayBranches(Array.from(event.target.selectedOptions, (option) => option.value))}>
                  {(directoryQuery.data?.branches ?? []).map((branch) => <option key={branch.id} value={branch.id}>{String(branch.name ?? "")}</option>)}
                </select>
              </label>
              <label className="attendance-checkbox"><input type="checkbox" checked={holidayDraft.recurs_annually} onChange={(event) => setHolidayDraft({ ...holidayDraft, recurs_annually: event.target.checked })} /> Repeats annually</label>
              <div className="organization-form-actions is-wide"><button className="employee-primary-button" type="submit"><Plus size={14} /> {editingHoliday ? "Save holiday" : "Add holiday"}</button>
                {editingHoliday && <button className="employee-secondary-button" type="button" onClick={() => {
                  setEditingHoliday(null);
                  setHolidayDraft({ name: "", date: "", description: "", recurs_annually: false });
                  setHolidayBranches([]);
                }}>Cancel</button>}
              </div>
            </form>
          </section>
        </section>
      )}

      {tab === "corrections" && (
        <section className="employee-table-card"><div className="employee-table-heading"><div className="employee-table-heading-title"><span className="employee-table-icon"><Check size={16} /></span>
          <div><h2>Attendance corrections</h2><p>Review requests while preserving revision history.</p></div></div></div>
          <div className="employee-table-scroll"><table className="employee-table"><thead><tr><th>EMPLOYEE</th><th>DATE</th><th>REQUESTED IN</th><th>REQUESTED OUT</th><th>REQUEST REASON</th><th>REVIEW NOTE</th><th>STATUS</th>{canReview && <th>ACTION</th>}</tr></thead>
            <tbody>{(correctionsQuery.data?.results ?? []).filter(isDataRow).map((correction) => <tr key={correction.id}><td>{String(correction.employee_name ?? "Employee")}</td>
              <td>{String(correction.attendance_date ?? "")}</td><td>{formatTime(correction.requested_clock_in_at)}</td><td>{formatTime(correction.requested_clock_out_at)}</td>
              <td>{String(correction.reason ?? "")}</td><td>{String(correction.review_reason ?? "—")}</td><td><span className={`employee-status-badge status-${String(correction.status)}`}>{String(correction.status)}</span></td>
              {canReview && <td>{correction.status === "pending" && <div className="attendance-actions">
                <button type="button" aria-label="Approve correction" className="employee-view-link" onClick={() => void reviewCorrection(correction.id, "approve")}>Approve</button>
                <button type="button" aria-label="Reject correction" className="employee-view-link is-danger" onClick={() => void reviewCorrection(correction.id, "reject")}>Reject</button>
              </div>}</td>}</tr>)}</tbody></table></div>
          {correctionsQuery.isError && <p className="employee-alert employee-alert-error">{correctionsQuery.error.message}</p>}
          {!(correctionsQuery.data?.results.length) && <div className="employee-state compact">No correction requests to display.</div>}
          <div className="employee-table-heading"><div className="employee-table-heading-title"><span className="employee-table-icon"><FileClock size={16} /></span>
            <div><h2>Correction revision history</h2><p>Approved changes retain before-and-after attendance values and the reviewer.</p></div></div></div>
          <div className="employee-table-scroll"><table className="employee-table"><thead><tr><th>RECORDED</th><th>EMPLOYEE ID</th><th>PREVIOUS</th><th>APPROVED VALUES</th><th>REVIEWER</th><th>REASON</th></tr></thead>
            <tbody>{(revisionsQuery.data ?? []).filter(isDataRow).map((revision) => <tr key={revision.id}>
              <td>{formatTime(revision.created_at)}</td><td>{String(revision.employee_id ?? "")}</td>
              <td>{formatTime(revision.previous_clock_in_at)} – {formatTime(revision.previous_clock_out_at)}</td>
              <td>{formatTime(revision.new_clock_in_at)} – {formatTime(revision.new_clock_out_at)}</td>
              <td>{String(revision.actor ?? "")}</td><td>{String(revision.reason ?? "")}</td>
            </tr>)}</tbody></table></div>
          {revisionsQuery.isError && <p className="employee-alert employee-alert-error">{revisionsQuery.error.message}</p>}
        </section>
      )}

      {tab === "rules" && canManage && (
        <section className="employee-form-card attendance-rules-card">
          <div className="employee-form-card-heading"><div><h2>Organization attendance policy</h2><p>Official schedule and calculation thresholds.</p></div></div>
          {policyQuery.data && (
            <form className="organization-fields" onSubmit={(event) => void savePolicy(event)}>
              <FieldInput label="Official start time" type="time" value={policyDraft.official_start_time ?? String(policyQuery.data.official_start_time ?? "")} onChange={(value) => setPolicyDraft({ ...policyDraft, official_start_time: value })} required />
              <FieldInput label="Official end time" type="time" value={policyDraft.official_end_time ?? String(policyQuery.data.official_end_time ?? "")} onChange={(value) => setPolicyDraft({ ...policyDraft, official_end_time: value })} required />
              <FieldInput label="Grace period (minutes)" type="number" value={policyDraft.grace_period_minutes ?? String(policyQuery.data.grace_period_minutes ?? 0)} onChange={(value) => setPolicyDraft({ ...policyDraft, grace_period_minutes: value })} />
              <FieldInput label="Minimum work (minutes)" type="number" value={policyDraft.minimum_working_minutes ?? String(policyQuery.data.minimum_working_minutes ?? 0)} onChange={(value) => setPolicyDraft({ ...policyDraft, minimum_working_minutes: value })} />
              <FieldInput label="Overtime threshold (minutes)" type="number" value={policyDraft.overtime_threshold_minutes ?? String(policyQuery.data.overtime_threshold_minutes ?? 0)} onChange={(value) => setPolicyDraft({ ...policyDraft, overtime_threshold_minutes: value })} />
              <label className="organization-field">Default shift<select value={policyDraft.default_shift ?? String(policyQuery.data.default_shift ?? "")} onChange={(event) => setPolicyDraft({ ...policyDraft, default_shift: event.target.value })}><option value="">Official hours</option>
                {(shiftsQuery.data ?? []).map((shift) => <option key={shift.id} value={shift.id}>{String(shift.name)}</option>)}</select></label>
              <FieldInput label="Working days (0 Mon – 6 Sun)" value={policyDraft.working_days ?? (Array.isArray(policyQuery.data.working_days) ? policyQuery.data.working_days.join(",") : "0,1,2,3,4")} onChange={(value) => setPolicyDraft({ ...policyDraft, working_days: value })} />
              <div className="organization-form-actions is-wide"><button className="employee-primary-button" type="submit">Save attendance rules</button></div>
            </form>
          )}
          {policyQuery.isError && <p className="employee-alert employee-alert-error">{policyQuery.error.message}</p>}
        </section>
      )}
    </section>
  );
}

function Metric({ title, value }: { title: string; value: unknown }) {
  return <article className="metric-card"><span className="metric-title">{title}</span><strong className="metric-value">{value === undefined ? "—" : String(value)}</strong></article>;
}

function FieldInput({ label, type = "text", value, onChange, required = false }: {
  label: string; type?: string; value: string; onChange: (value: string) => void; required?: boolean;
}) {
  return <label className="organization-field">{label}<input type={type} value={value} required={required}
    min={type === "number" ? 0 : undefined} onChange={(event) => onChange(event.target.value)} /></label>;
}

function AttendanceTable({ rows }: { rows: AttendanceRecord[] }) {
  return <div className="employee-table-scroll"><table className="employee-table"><thead><tr>
    <th>DATE</th><th>EMPLOYEE</th><th>CLOCK IN</th><th>CLOCK OUT</th><th>NET HOURS</th><th>LATE</th><th>STATUS</th>
  </tr></thead><tbody>{rows.map((row, index) => <tr key={String(row.id ?? `${row.employee}-${index}`)}>
    <td>{String(row.attendance_date ?? "—")}{row.is_derived && <small className="attendance-derived"> derived</small>}</td>
    <td>{String(row.employee_name ?? "You")}</td><td>{formatTime(row.clock_in_at)}</td><td>{formatTime(row.clock_out_at)}</td>
    <td>{formatMinutes(row.net_working_minutes)}</td><td>{formatMinutes(row.late_minutes)}</td>
    <td><span className={`employee-status-badge status-${String(row.status ?? "")}`}>{String(row.status ?? "—").replaceAll("_", " ")}</span></td>
  </tr>)}</tbody></table>{!rows.length && <div className="employee-state compact">No attendance records match this view.</div>}</div>;
}
