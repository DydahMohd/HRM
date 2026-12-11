import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CalendarDays,
  Check,
  CircleAlert,
  Download,
  FileText,
  Plus,
  Settings2,
  Users,
  Wallet,
  X,
} from "lucide-react";
import { useMemo, useState, type FormEvent } from "react";
import { useAuth } from "../auth/AuthContext";
import { isRecordValue } from "../../lib/apiClient";

type Tab = "overview" | "requests" | "new" | "approvals" | "balances" | "calendar" | "settings" | "reports";
type RecordRow = Record<string, unknown> & { id: string };
type Page<T> = { count: number; results: T[] };
type LeaveType = RecordRow & {
  name: string;
  code: string;
  is_paid: boolean;
  annual_entitlement: string | number;
  accrual_method: string;
  status: string;
  allow_half_day: boolean;
  requires_document: boolean;
};
type LeaveRequest = RecordRow & {
  employee_name?: string;
  employee_number?: string;
  leave_type_name?: string;
  start_date?: string;
  end_date?: string;
  total_days?: string;
  reason?: string;
  status?: string;
  half_day?: boolean;
  half_day_period?: string;
  approvals?: Array<RecordRow & {
    sequence?: number;
    status?: string;
    events?: Array<RecordRow & { actor_name?: string; comments?: string; action?: string }>;
    delegations?: Array<RecordRow & { delegated_by_name?: string; delegate_to_name?: string; reason?: string }>;
  }>;
};
type Balance = Record<string, unknown> & { employee: string; leave_type: string; leave_type_name: string };

const navItems: Array<{ id: Tab; label: string; icon: typeof CalendarDays }> = [
  { id: "overview", label: "Overview", icon: CalendarDays },
  { id: "requests", label: "Applications", icon: FileText },
  { id: "new", label: "New request", icon: Plus },
  { id: "approvals", label: "Approvals", icon: Check },
  { id: "balances", label: "Balances", icon: Wallet },
  { id: "calendar", label: "Leave calendar", icon: CalendarDays },
  { id: "reports", label: "Reports", icon: Download },
  { id: "settings", label: "Types & policy", icon: Settings2 },
];

const accrualOptions = [
  ["annual_allocation", "Annual allocation"],
  ["monthly", "Monthly accrual"],
  ["pro_rata", "Pro-rata accrual"],
  ["custom", "Custom (manual ledger)"],
];
const employmentTypes = ["full_time", "part_time", "fixed_term", "temporary", "contractor", "intern"];

function isRow(value: unknown): value is RecordRow {
  return isRecordValue(value) && typeof value.id === "string";
}

async function fetchPage<T>(apiRequest: ReturnType<typeof useAuth>["apiRequest"], path: string, signal?: AbortSignal): Promise<Page<T>> {
  const result = await apiRequest(path, { signal });
  if (!isRecordValue(result) || typeof result.count !== "number" || !Array.isArray(result.results)) {
    throw new Error("The leave service returned an invalid paginated response.");
  }
  return { count: result.count, results: result.results as T[] };
}

async function fetchAll<T>(apiRequest: ReturnType<typeof useAuth>["apiRequest"], endpoint: string, signal?: AbortSignal) {
  const output: T[] = [];
  let page = 1;
  let count = 0;
  do {
    const join = endpoint.includes("?") ? "&" : "?";
    const result = await fetchPage<T>(apiRequest, `${endpoint}${join}page=${page}&page_size=100`, signal);
    output.push(...result.results);
    count = result.count;
    page += 1;
  } while (output.length < count);
  return output;
}

function localDate(date: Date) {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

function formatDate(value: unknown) {
  if (typeof value !== "string" || !value) return "—";
  const parsed = new Date(`${value.slice(0, 10)}T12:00:00`);
  return Number.isNaN(parsed.getTime())
    ? value
    : new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", year: "numeric" }).format(parsed);
}

function statusLabel(value: unknown) {
  return typeof value === "string" ? value.replaceAll("_", " ") : "—";
}

export function LeavePage() {
  const { apiRequest, session } = useAuth();
  const client = useQueryClient();
  const roles = session?.user.roles ?? [];
  const canManage = roles.some((role) => ["Super Administrator", "HR Administrator", "HR Officer"].includes(role));
  const canApprove = roles.some((role) => ["Super Administrator", "HR Administrator", "HR Officer", "Department Manager"].includes(role));
  const canDashboard = canManage || roles.includes("Department Manager");
  const [tab, setTab] = useState<Tab>(canDashboard ? "overview" : "requests");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [requestStatus, setRequestStatus] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [ledgerPage, setLedgerPage] = useState(1);
  const [inboxPage, setInboxPage] = useState(1);
  const [notificationPage, setNotificationPage] = useState(1);
  const [calendarPage, setCalendarPage] = useState(1);
  const [calendarMode, setCalendarMode] = useState<"month" | "week" | "list">("month");
  const [calendarAnchor, setCalendarAnchor] = useState(() => new Date());
  const [calendarDepartment, setCalendarDepartment] = useState("");
  const [calendarBranch, setCalendarBranch] = useState("");
  const [reportFrom, setReportFrom] = useState("");
  const [reportTo, setReportTo] = useState("");
  const [reportDepartment, setReportDepartment] = useState("");
  const [reportBranch, setReportBranch] = useState("");
  const [reportType, setReportType] = useState("");
  const [selectedType, setSelectedType] = useState<LeaveType | null>(null);
  const [typeDraft, setTypeDraft] = useState<Record<string, string>>({});
  const [workflowDraft, setWorkflowDraft] = useState({ leave_type: "", sequence: "1", approver_type: "manager", approver_role_code: "", approver_employee: "" });
  const [policyDraft, setPolicyDraft] = useState<Record<string, string>>({});
  const [requestDraft, setRequestDraft] = useState({ leave_type: "", start_date: "", end_date: "", reason: "", half_day: false, half_day_period: "morning", supporting_document: null as File | null });
  const [adjustmentDraft, setAdjustmentDraft] = useState({ employee: "", leave_type: "", effective_date: localDate(new Date()), amount: "", reason: "" });
  const [activeBalance, setActiveBalance] = useState<Balance | null>(null);
  const [reviewComment, setReviewComment] = useState<Record<string, string>>({});
  const [clarificationReply, setClarificationReply] = useState<Record<string, string>>({});
  const [delegationTarget, setDelegationTarget] = useState<Record<string, string>>({});
  const [delegationReason, setDelegationReason] = useState<Record<string, string>>({});

  const typeQuery = useQuery({
    queryKey: ["leave-types"],
    queryFn: ({ signal }) => fetchAll<LeaveType>(apiRequest, "/api/v1/leave/types/", signal),
  });
  const requestQueryString = useMemo(() => {
    const params = new URLSearchParams();
    params.set("page", String(page));
    params.set("page_size", "25");
    if (requestStatus) params.set("status", requestStatus);
    if (search.trim()) params.set("search", search.trim());
    return params.toString();
  }, [page, requestStatus, search]);
  const requestsQuery = useQuery({
    queryKey: ["leave-requests", requestQueryString],
    enabled: tab === "requests" || tab === "reports",
    queryFn: ({ signal }) => fetchPage<LeaveRequest>(apiRequest, `/api/v1/leave/requests/?${requestQueryString}`, signal),
  });
  const dashboardQuery = useQuery({
    queryKey: ["leave-dashboard"],
    enabled: canDashboard && tab === "overview",
    queryFn: async ({ signal }) => {
      const result = await apiRequest("/api/v1/leave/dashboard/", { signal });
      if (!isRecordValue(result) || !isRecordValue(result.metrics)) throw new Error("The leave dashboard response is invalid.");
      return result;
    },
  });
  const inboxQuery = useQuery({
    queryKey: ["leave-approvals", inboxPage],
    enabled: canApprove && tab === "approvals",
    queryFn: ({ signal }) => fetchPage<RecordRow>(apiRequest, `/api/v1/leave/approvals/?page=${inboxPage}&page_size=25`, signal),
  });
  const delegatesQuery = useQuery({
    queryKey: ["leave-approver-delegates"],
    enabled: canApprove && tab === "approvals",
    queryFn: ({ signal }) => fetchPage<RecordRow>(apiRequest, "/api/v1/leave/approver-delegates/?page_size=100", signal),
  });
  const balancesQuery = useQuery({
    queryKey: ["leave-balances"],
    enabled: tab === "balances" || tab === "reports",
    queryFn: ({ signal }) => fetchAll<Balance>(apiRequest, "/api/v1/leave/balances/", signal),
  });
  const ledgerQueryString = useMemo(() => {
    const params = new URLSearchParams({ page: String(ledgerPage), page_size: "25" });
    if (adjustmentDraft.employee) params.set("employee", adjustmentDraft.employee);
    return params.toString();
  }, [ledgerPage, adjustmentDraft.employee]);
  const ledgerQuery = useQuery({
    queryKey: ["leave-ledger", ledgerQueryString],
    enabled: tab === "balances",
    queryFn: ({ signal }) => fetchPage<RecordRow>(
      apiRequest,
      `/api/v1/leave/ledger/?${ledgerQueryString}`,
      signal,
    ),
  });
  const policyQuery = useQuery({
    queryKey: ["leave-policy"],
    enabled: canManage && tab === "settings",
    queryFn: async ({ signal }) => {
      const result = await apiRequest("/api/v1/leave/policy/", { signal });
      if (!isRecordValue(result)) throw new Error("The leave policy response is invalid.");
      return result;
    },
  });
  const workflowsQuery = useQuery({
    queryKey: ["leave-workflows"],
    enabled: canManage && tab === "settings",
    queryFn: ({ signal }) => fetchAll<RecordRow>(apiRequest, "/api/v1/leave/workflow-steps/", signal),
  });
  const notificationsQuery = useQuery({
    queryKey: ["leave-notifications", notificationPage],
    queryFn: ({ signal }) => fetchPage<RecordRow>(apiRequest, `/api/v1/leave/notifications/?page=${notificationPage}&page_size=20`, signal),
  });
  const directoryQuery = useQuery({
    queryKey: ["leave-directory"],
    enabled: (canManage && (tab === "settings" || tab === "balances"))
      || (canDashboard && (tab === "reports" || tab === "calendar")),
    queryFn: async ({ signal }) => {
      const [employees, departments, branches] = await Promise.all([
        fetchAll<RecordRow>(apiRequest, "/api/v1/employees/", signal),
        fetchAll<RecordRow>(apiRequest, "/api/v1/departments/", signal),
        fetchAll<RecordRow>(apiRequest, "/api/v1/branches/", signal),
      ]);
      return { employees, departments, branches };
    },
  });

  const calendarRange = useMemo(() => {
    const anchor = new Date(calendarAnchor.getFullYear(), calendarAnchor.getMonth(), calendarAnchor.getDate());
    let start: Date;
    let end: Date;
    if (calendarMode === "week") {
      start = new Date(anchor);
      start.setDate(anchor.getDate() - ((anchor.getDay() + 6) % 7));
      end = new Date(start);
      end.setDate(start.getDate() + 6);
    } else {
      start = new Date(anchor.getFullYear(), anchor.getMonth(), 1);
      const offset = (start.getDay() + 6) % 7;
      start.setDate(start.getDate() - offset);
      end = new Date(anchor.getFullYear(), anchor.getMonth() + 1, 0);
      const endOffset = 6 - ((end.getDay() + 6) % 7);
      end.setDate(end.getDate() + endOffset);
    }
    return { start: localDate(start), end: localDate(end) };
  }, [calendarAnchor, calendarMode]);
  const calendarQueryString = useMemo(() => {
    const params = new URLSearchParams({
      start: calendarRange.start,
      end: calendarRange.end,
      page: String(calendarPage),
      page_size: "100",
    });
    if (calendarDepartment) params.set("department", calendarDepartment);
    if (calendarBranch) params.set("branch", calendarBranch);
    return params.toString();
  }, [calendarRange, calendarDepartment, calendarBranch, calendarPage]);
  const calendarQuery = useQuery({
    queryKey: ["leave-calendar", calendarQueryString],
    enabled: tab === "calendar",
    queryFn: ({ signal }) => fetchPage<RecordRow>(
      apiRequest,
      `/api/v1/leave/calendar/?${calendarQueryString}`,
      signal,
    ),
  });
  const reportQueryString = useMemo(() => {
    const params = new URLSearchParams();
    params.set("page_size", "100");
    if (reportFrom) params.set("from", reportFrom);
    if (reportTo) params.set("to", reportTo);
    if (reportDepartment) params.set("department", reportDepartment);
    if (reportBranch) params.set("branch", reportBranch);
    if (reportType) params.set("leave_type", reportType);
    return params.toString();
  }, [reportFrom, reportTo, reportDepartment, reportBranch, reportType]);
  const reportQuery = useQuery({
    queryKey: ["leave-report", reportQueryString],
    enabled: tab === "reports",
    queryFn: ({ signal }) => fetchAll<LeaveRequest>(apiRequest, `/api/v1/leave/reports/?${reportQueryString}`, signal),
  });

  const activeTypes = (typeQuery.data ?? []).filter((item) => item.status === "active");
  const selectedRequestType = activeTypes.find((item) => item.id === requestDraft.leave_type);

  async function saveType(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const payload = {
      name: typeDraft.name,
      code: typeDraft.code,
      description: typeDraft.description ?? "",
      is_paid: typeDraft.is_paid === "true",
      annual_entitlement: Number(typeDraft.annual_entitlement || 0),
      max_consecutive_days: typeDraft.max_consecutive_days ? Number(typeDraft.max_consecutive_days) : null,
      requires_document: typeDraft.requires_document === "true",
      allow_half_day: typeDraft.allow_half_day === "true",
      accrual_method: typeDraft.accrual_method || "annual_allocation",
      carry_forward_enabled: typeDraft.carry_forward_enabled === "true",
      carry_forward_limit: Number(typeDraft.carry_forward_limit || 0),
      eligibility_min_service_days: Number(typeDraft.eligibility_min_service_days || 0),
      eligible_employment_types: (typeDraft.eligible_employment_types ?? "").split(",").map((item) => item.trim()).filter(Boolean),
      status: typeDraft.status || "active",
    };
    try {
      await apiRequest(`/api/v1/leave/types/${selectedType ? `${encodeURIComponent(selectedType.id)}/` : ""}`, {
        method: selectedType ? "PATCH" : "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      setTypeDraft({});
      setSelectedType(null);
      setNotice("Leave type saved. Verify entitlement and policy against approved local requirements.");
      await client.invalidateQueries({ queryKey: ["leave-types"] });
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "The leave type could not be saved.");
    }
  }

  async function saveWorkflow(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    try {
      const payload: Record<string, unknown> = {
        leave_type: workflowDraft.leave_type || null,
        sequence: Number(workflowDraft.sequence),
        approver_type: workflowDraft.approver_type,
        approver_role_code: workflowDraft.approver_type === "role" ? workflowDraft.approver_role_code : "",
        approver_employee: workflowDraft.approver_type === "employee" ? workflowDraft.approver_employee : null,
        is_active: true,
      };
      await apiRequest("/api/v1/leave/workflow-steps/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      setWorkflowDraft({ leave_type: "", sequence: String((workflowsQuery.data?.length ?? 0) + 1), approver_type: "manager", approver_role_code: "", approver_employee: "" });
      setNotice("Approval step added.");
      await client.invalidateQueries({ queryKey: ["leave-workflows"] });
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "The approval step could not be added.");
    }
  }

  async function toggleWorkflow(step: RecordRow) {
    setError("");
    try {
      await apiRequest(`/api/v1/leave/workflow-steps/${encodeURIComponent(step.id)}/`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ is_active: step.is_active !== true }),
      });
      await client.invalidateQueries({ queryKey: ["leave-workflows"] });
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "The workflow step could not be updated.");
    }
  }

  async function savePolicy(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const threshold = policyDraft.low_balance_threshold
      ?? (policyQuery.data?.low_balance_threshold === null ? "" : String(policyQuery.data?.low_balance_threshold ?? ""));
    try {
      await apiRequest("/api/v1/leave/policy/", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          leave_year_start_month: Number(policyDraft.leave_year_start_month ?? policyQuery.data?.leave_year_start_month),
          leave_year_start_day: Number(policyDraft.leave_year_start_day ?? policyQuery.data?.leave_year_start_day),
          allow_self_approval: (policyDraft.allow_self_approval ?? String(policyQuery.data?.allow_self_approval)) === "true",
          upcoming_notice_days: Number(policyDraft.upcoming_notice_days ?? policyQuery.data?.upcoming_notice_days),
          low_balance_threshold: threshold === "" ? null : Number(threshold),
          calendar_show_leave_type: (policyDraft.calendar_show_leave_type ?? String(policyQuery.data?.calendar_show_leave_type)) === "true",
        }),
      });
      setPolicyDraft({});
      setNotice("Leave policy updated.");
      await client.invalidateQueries({ queryKey: ["leave-policy"] });
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "The leave policy could not be updated.");
    }
  }

  async function submitRequest(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setNotice("");
    try {
      const body = new FormData();
      body.append("leave_type", requestDraft.leave_type);
      body.append("start_date", requestDraft.start_date);
      body.append("end_date", requestDraft.end_date);
      body.append("reason", requestDraft.reason);
      body.append("half_day", String(requestDraft.half_day));
      body.append("half_day_period", requestDraft.half_day ? requestDraft.half_day_period : "");
      if (requestDraft.supporting_document) body.append("supporting_document", requestDraft.supporting_document);
      await apiRequest("/api/v1/leave/requests/", { method: "POST", body });
      setRequestDraft({ leave_type: "", start_date: "", end_date: "", reason: "", half_day: false, half_day_period: "morning", supporting_document: null });
      setNotice("Leave application submitted.");
      setTab("requests");
      setPage(1);
      await Promise.all([
        client.invalidateQueries({ queryKey: ["leave-requests"] }),
        client.invalidateQueries({ queryKey: ["leave-approvals"] }),
        client.invalidateQueries({ queryKey: ["leave-notifications"] }),
        client.invalidateQueries({ queryKey: ["leave-balances"] }),
      ]);
    } catch (submitError) {
      setError(submitError instanceof Error ? submitError.message : "The leave application could not be submitted.");
    }
  }

  async function requestAction(id: string, action: string, body: Record<string, string> = {}) {
    setError("");
    try {
      await apiRequest(`/api/v1/leave/requests/${encodeURIComponent(id)}/${action}/`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      setNotice(action === "cancel" ? "Leave request cancelled." : "Leave request updated.");
      await Promise.all([
        client.invalidateQueries({ queryKey: ["leave-requests"] }),
        client.invalidateQueries({ queryKey: ["leave-approvals"] }),
        client.invalidateQueries({ queryKey: ["leave-balances"] }),
        client.invalidateQueries({ queryKey: ["leave-notifications"] }),
      ]);
    } catch (actionError) {
      setError(actionError instanceof Error ? actionError.message : "The leave request could not be updated.");
    }
  }

  async function reviewRequest(id: string, decision: "approve" | "reject" | "request-clarification") {
    const comments = reviewComment[id]?.trim();
    if (!comments) {
      setError("Enter comments before reviewing this request.");
      return;
    }
    await requestAction(id, decision, { comments });
    setReviewComment({ ...reviewComment, [id]: "" });
  }

  async function delegateApproval(id: string) {
    const delegateTo = delegationTarget[id];
    const reason = delegationReason[id]?.trim();
    if (!delegateTo || !reason) {
      setError("Choose an authorized approver and enter a delegation reason.");
      return;
    }
    setError("");
    try {
      await apiRequest(`/api/v1/leave/requests/${encodeURIComponent(id)}/delegate/`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ delegate_to: delegateTo, reason }),
      });
      setNotice("Leave approval delegated and recorded in the approval history.");
      await Promise.all([
        client.invalidateQueries({ queryKey: ["leave-approvals"] }),
        client.invalidateQueries({ queryKey: ["leave-approver-delegates"] }),
        client.invalidateQueries({ queryKey: ["leave-notifications"] }),
        client.invalidateQueries({ queryKey: ["leave-requests"] }),
      ]);
    } catch (delegationError) {
      setError(delegationError instanceof Error ? delegationError.message : "The approval could not be delegated.");
    }
  }

  async function respondToRequest(id: string) {
    const comments = clarificationReply[id]?.trim();
    if (!comments) {
      setError("Enter a clarification response.");
      return;
    }
    await requestAction(id, "respond", { comments });
    setClarificationReply({ ...clarificationReply, [id]: "" });
  }

  async function markNotificationRead(notification: RecordRow) {
    try {
      await apiRequest(`/api/v1/leave/notifications/${encodeURIComponent(notification.id)}/read/`, { method: "POST" });
      await client.invalidateQueries({ queryKey: ["leave-notifications"] });
    } catch (readError) {
      setError(readError instanceof Error ? readError.message : "Notification could not be marked read.");
    }
  }

  async function saveAdjustment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeBalance) return;
    setError("");
    try {
      await apiRequest("/api/v1/leave/balances/adjustments/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...adjustmentDraft, employee: activeBalance.employee, leave_type: activeBalance.leave_type }),
      });
      setActiveBalance(null);
      setAdjustmentDraft({ employee: "", leave_type: "", effective_date: localDate(new Date()), amount: "", reason: "" });
      setNotice("Balance adjustment recorded in the leave ledger.");
      await Promise.all([
        client.invalidateQueries({ queryKey: ["leave-balances"] }),
        client.invalidateQueries({ queryKey: ["leave-ledger"] }),
      ]);
    } catch (adjustError) {
      setError(adjustError instanceof Error ? adjustError.message : "The balance adjustment could not be recorded.");
    }
  }

  async function exportCsv() {
    setError("");
    try {
      const rows = await fetchAll<LeaveRequest>(apiRequest, `/api/v1/leave/reports/?${reportQueryString}`);
      const columns = ["employee_name", "employee_number", "leave_type_name", "start_date", "end_date", "total_days", "status", "reason"];
      const quote = (value: unknown) => `"${String(value ?? "").replaceAll('"', '""')}"`;
      const csv = [columns.join(","), ...rows.map((row) => columns.map((column) => quote(row[column])).join(","))].join("\r\n");
      const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = `leave-report-${reportFrom || "all"}-${reportTo || localDate(new Date())}.csv`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (exportError) {
      setError(exportError instanceof Error ? exportError.message : "Leave report export failed.");
    }
  }

  const requestRows = requestsQuery.data?.results ?? [];
  const filterableRows = requestRows.filter((item) =>
    `${item.employee_name ?? ""} ${item.employee_number ?? ""} ${item.leave_type_name ?? ""} ${item.reason ?? ""}`
      .toLowerCase().includes(search.toLowerCase()),
  );
  const currentMetric = isRecordValue(dashboardQuery.data?.metrics) ? dashboardQuery.data.metrics : {};
  const calendarRows = calendarQuery.data?.results ?? [];

  return (
    <section className="leave-page">
      <div className="page-heading">
        <div><div className="eyebrow">PEOPLE OPERATIONS</div><h1>Leave management</h1>
          <p className="page-subtitle">Applications, approvals, balances, and employee availability.</p></div>
        {canManage && <span className="leave-config-note">Policy-driven · organization scoped</span>}
      </div>

      <nav className="leave-tabs" aria-label="Leave sections">
        {navItems.filter((item) =>
          (item.id !== "overview" || canDashboard)
          && (item.id !== "approvals" || canApprove)
          && (item.id !== "settings" || canManage)
          && (item.id !== "reports" || canDashboard),
        ).map(({ id, label, icon: Icon }) => (
          <button key={id} type="button" className={tab === id ? "leave-tab is-active" : "leave-tab"}
            aria-current={tab === id ? "page" : undefined} onClick={() => { setTab(id); setPage(1); }}>
            <Icon size={15} />{label}
          </button>
        ))}
      </nav>

      {(error || typeQuery.error || requestsQuery.error || dashboardQuery.error || inboxQuery.error || delegatesQuery.error || balancesQuery.error || ledgerQuery.error || policyQuery.error || workflowsQuery.error || notificationsQuery.error || directoryQuery.error || calendarQuery.error || reportQuery.error) && (
        <div className="employee-alert employee-alert-error" role="alert">
          <CircleAlert size={15} /> {error || typeQuery.error?.message || requestsQuery.error?.message || dashboardQuery.error?.message || inboxQuery.error?.message || delegatesQuery.error?.message || balancesQuery.error?.message || ledgerQuery.error?.message || policyQuery.error?.message || workflowsQuery.error?.message || notificationsQuery.error?.message || directoryQuery.error?.message || calendarQuery.error?.message || reportQuery.error?.message}
        </div>
      )}
      {notice && <p className="employee-alert employee-alert-success" role="status">{notice}</p>}

      {tab === "overview" && canDashboard && (
        <>
          {dashboardQuery.isPending ? <div className="employee-state">Loading leave data…</div> : (
            <section className="leave-metric-grid" aria-label="Leave metrics">
              <Metric title="Currently on leave" value={currentMetric.employees_currently_on_leave} />
              <Metric title="Pending applications" value={currentMetric.pending_applications} />
              <Metric title="Approved this year" value={currentMetric.approved_applications} />
              <Metric title="Rejected this year" value={currentMetric.rejected_applications} />
              <Metric title="Leave utilization" value={`${String(currentMetric.leave_utilization_percentage ?? 0)}%`} />
            </section>
          )}
          <section className="leave-dashboard-grid">
            <article className="employee-info-card leave-distribution">
              <div className="panel-heading"><div><h2>Department leave distribution</h2><p>Employees currently on approved leave</p></div></div>
              {(Array.isArray(dashboardQuery.data?.department_distribution) ? dashboardQuery.data.department_distribution : [])
                .filter(isRecordValue).map((item) => <div className="leave-distribution-row" key={String(item.department_id ?? item.department)}>
                  <span>{String(item.department)}</span><strong>{String(item.employees_on_leave ?? 0)} people</strong>
                  <small>{String(item.leave_days ?? 0)} approved days</small>
                </div>)}
              {dashboardQuery.data && (!Array.isArray(dashboardQuery.data.department_distribution) || dashboardQuery.data.department_distribution.length === 0)
                && <div className="employee-state compact">No employees are currently on approved leave.</div>}
            </article>
            <article className="employee-info-card leave-upcoming">
              <div className="panel-heading"><div><h2>Upcoming leave</h2><p>Approved leave starting within 30 days</p></div></div>
              {(Array.isArray(dashboardQuery.data?.upcoming_leave) ? dashboardQuery.data.upcoming_leave : [])
                .filter(isRecordValue).map((item) => <div className="leave-upcoming-row" key={String(item.id)}>
                  <div><strong>{String(item.employee_name)}</strong><span>{String(item.leave_type)} · {String(item.total_days)} days</span></div>
                  <time>{formatDate(item.start_date)}</time>
                </div>)}
              {dashboardQuery.data && (!Array.isArray(dashboardQuery.data.upcoming_leave) || dashboardQuery.data.upcoming_leave.length === 0)
                && <div className="employee-state compact">No upcoming leave to display.</div>}
            </article>
          </section>
          <section className="employee-info-card leave-notification-panel">
            <div className="panel-heading"><div><h2>Leave notifications</h2><p>Application updates and approval requests</p></div>
              <span className="employee-count">{notificationsQuery.data?.count ?? 0}</span></div>
            {(notificationsQuery.data?.results ?? []).filter(isRow).map((item) => <div className="leave-notification-row" key={item.id}>
              <span className={`leave-notification-dot ${item.read_at ? "is-read" : ""}`} />
              <p>{String(item.message ?? "")}</p><small>{formatDate(item.created_at)}</small>
              {!item.read_at && <button className="employee-text-button" type="button" onClick={() => void markNotificationRead(item)}>Mark read</button>}
            </div>)}
            {notificationsQuery.data && notificationsQuery.data.results.length === 0 && <div className="employee-state compact">No leave notifications.</div>}
            <Pagination count={notificationsQuery.data?.count ?? 0} page={notificationPage} onPage={setNotificationPage} />
          </section>
        </>
      )}

      {tab === "requests" && (
        <section className="employee-table-card">
          <div className="employee-table-heading"><div className="employee-table-heading-title"><span className="employee-table-icon"><FileText size={16} /></span>
            <div><h2>Leave applications</h2><p>Applications visible to your role and reporting scope.</p></div></div>
            <span className="employee-count">{requestsQuery.data?.count ?? 0} records</span>
          </div>
          <div className="leave-list-toolbar">
            <input aria-label="Search leave requests" value={search} onChange={(event) => { setSearch(event.target.value); setPage(1); }} placeholder="Search employee, type, or reason…" />
            <select aria-label="Filter by leave status" value={requestStatus} onChange={(event) => { setRequestStatus(event.target.value); setPage(1); }}>
              <option value="">All statuses</option>{["pending", "clarification", "approved", "rejected", "cancelled"].map((item) => <option key={item} value={item}>{statusLabel(item)}</option>)}
            </select>
            <button type="button" className="employee-primary-button" onClick={() => setTab("new")}><Plus size={14} /> New request</button>
          </div>
          <LeaveRequestTable rows={filterableRows} onCancel={(id) => void requestAction(id, "cancel")} onRespond={(id) => void respondToRequest(id)} clarificationReply={clarificationReply} setClarificationReply={setClarificationReply} />
          <Pagination count={requestsQuery.data?.count ?? 0} page={page} onPage={setPage} />
        </section>
      )}

      {tab === "new" && (
        <div className="leave-new-grid">
          <section className="employee-form-card">
            <div className="employee-form-card-heading"><div><h2>Request leave</h2><p>Working days are calculated using your assigned shift, organization holidays, and weekends.</p></div></div>
            <form className="leave-form-grid" onSubmit={(event) => void submitRequest(event)}>
              <label className="organization-field is-wide">Leave type<select required value={requestDraft.leave_type} onChange={(event) => setRequestDraft({ ...requestDraft, leave_type: event.target.value })}>
                <option value="">Select leave type</option>{activeTypes.map((item) => <option key={item.id} value={item.id}>{item.name}{item.is_paid ? "" : " · unpaid"}</option>)}
              </select></label>
              <label className="organization-field">Start date<input type="date" required min={localDate(new Date())} value={requestDraft.start_date} onChange={(event) => setRequestDraft({ ...requestDraft, start_date: event.target.value })} /></label>
              <label className="organization-field">End date<input type="date" required min={requestDraft.start_date || localDate(new Date())} value={requestDraft.end_date} onChange={(event) => setRequestDraft({ ...requestDraft, end_date: event.target.value })} /></label>
              <label className="organization-field is-wide">Reason<textarea required maxLength={2000} value={requestDraft.reason} onChange={(event) => setRequestDraft({ ...requestDraft, reason: event.target.value })} /></label>
              {selectedRequestType?.allow_half_day && <label className="leave-checkbox is-wide"><input type="checkbox" checked={requestDraft.half_day} onChange={(event) => setRequestDraft({ ...requestDraft, half_day: event.target.checked })} /> Request a half day</label>}
              {requestDraft.half_day && <label className="organization-field">Half-day period<select value={requestDraft.half_day_period} onChange={(event) => setRequestDraft({ ...requestDraft, half_day_period: event.target.value })}><option value="morning">Morning</option><option value="afternoon">Afternoon</option></select></label>}
              <label className="organization-field is-wide">Supporting document<input type="file" required={selectedRequestType?.requires_document ?? false} accept=".pdf,.jpg,.jpeg,.png,.webp" onChange={(event) => setRequestDraft({ ...requestDraft, supporting_document: event.target.files?.[0] ?? null })} />
                <small className="leave-hint">PDF, JPEG, PNG or WebP.{selectedRequestType?.requires_document ? " Required for this leave type." : ""}</small>
              </label>
              <div className="organization-form-actions is-wide"><button className="employee-primary-button" type="submit"><Plus size={14} /> Submit leave request</button></div>
            </form>
          </section>
          <aside className="employee-info-card">
            <div className="panel-heading"><div><h2>Available leave types</h2><p>Configuration and eligibility vary by organization policy.</p></div></div>
            {activeTypes.map((item) => <div className="leave-type-summary" key={item.id}><strong>{item.name}</strong>
              <span>{item.is_paid ? "Paid" : "Unpaid"} · {String(item.accrual_method).replaceAll("_", " ")}</span></div>)}
            {typeQuery.isError && <p className="employee-alert employee-alert-error">{typeQuery.error.message}</p>}
          </aside>
        </div>
      )}

      {tab === "approvals" && canApprove && (
        <section className="leave-approval-list">
          <div className="employee-table-heading"><div className="employee-table-heading-title"><span className="employee-table-icon"><Check size={16} /></span>
            <div><h2>Approval inbox</h2><p>Review assigned requests with comments; decisions are retained in the approval history.</p></div></div>
            <span className="employee-count">{inboxQuery.data?.count ?? 0} pending</span>
          </div>
          {(inboxQuery.data?.results ?? []).filter(isRow).map((item) => {
            const leaveRequest = isRecordValue(item.request) ? item.request as LeaveRequest : null;
            const approval = isRecordValue(item.approval) ? item.approval : null;
            if (!leaveRequest || !approval) return null;
            return <article className="leave-approval-card" key={String(approval.id)}>
              <div className="leave-approval-heading"><div><strong>{String(leaveRequest.employee_name ?? "Employee")}</strong>
                <span>{String(leaveRequest.leave_type_name)} · {String(leaveRequest.total_days)} working days</span></div>
                <span className="employee-status-badge status-pending">Step {String(approval.sequence)} · pending</span></div>
              <p className="leave-reason">{String(leaveRequest.reason ?? "")}</p>
              <p className="leave-date-range">{formatDate(leaveRequest.start_date)} – {formatDate(leaveRequest.end_date)}</p>
              {Array.isArray(approval.events) && approval.events.filter(isRecordValue).map((event) => <p className="leave-event" key={String(event.id)}>
                {String(event.actor_name)} · {statusLabel(event.action)}: {String(event.comments ?? "")}</p>)}
              {Array.isArray(approval.delegations) && approval.delegations.filter(isRecordValue).map((delegation) => <p className="leave-event" key={String(delegation.id)}>
                Delegated by {String(delegation.delegated_by_name)} to {String(delegation.delegate_to_name)}: {String(delegation.reason)}</p>)}
              <div className="leave-review-controls">
                <textarea aria-label={`Comments for ${String(leaveRequest.employee_name)}`} placeholder="Required review comments…" value={reviewComment[String(leaveRequest.id)] ?? ""}
                  onChange={(event) => setReviewComment({ ...reviewComment, [String(leaveRequest.id)]: event.target.value })} />
                <button className="employee-primary-button" type="button" onClick={() => void reviewRequest(String(leaveRequest.id), "approve")}><Check size={14} /> Approve</button>
                <button className="employee-secondary-button" type="button" onClick={() => void reviewRequest(String(leaveRequest.id), "request-clarification")}>Clarify</button>
                <button className="leave-reject-button" type="button" onClick={() => void reviewRequest(String(leaveRequest.id), "reject")}>Reject</button>
              </div>
              <div className="leave-delegation-controls">
                <label>Delegate to
                  <select
                    value={delegationTarget[String(leaveRequest.id)] ?? ""}
                    onChange={(event) => setDelegationTarget({ ...delegationTarget, [String(leaveRequest.id)]: event.target.value })}
                  >
                    <option value="">Select an authorized approver</option>
                    {(delegatesQuery.data?.results ?? []).filter(isRow).map((delegate) => (
                      <option key={delegate.id} value={delegate.id}>{String(delegate.name)} · {String(delegate.email)}</option>
                    ))}
                  </select>
                </label>
                <input
                  aria-label={`Delegation reason for ${String(leaveRequest.employee_name)}`}
                  value={delegationReason[String(leaveRequest.id)] ?? ""}
                  onChange={(event) => setDelegationReason({ ...delegationReason, [String(leaveRequest.id)]: event.target.value })}
                  placeholder="Reason for delegation"
                  maxLength={500}
                />
                <button className="employee-secondary-button" type="button" onClick={() => void delegateApproval(String(leaveRequest.id))}>Delegate</button>
              </div>
            </article>;
          })}
          {inboxQuery.isPending && <div className="employee-state">Loading approval inbox…</div>}
          {inboxQuery.data && inboxQuery.data.results.length === 0 && <div className="employee-state">No leave requests are awaiting your approval.</div>}
          <Pagination count={inboxQuery.data?.count ?? 0} page={inboxPage} onPage={setInboxPage} />
        </section>
      )}

      {tab === "balances" && (
        <section className="employee-table-card">
          <div className="employee-table-heading"><div className="employee-table-heading-title"><span className="employee-table-icon"><Wallet size={16} /></span>
            <div><h2>Leave balances</h2><p>Ledger-derived accrual, usage, carry-forward, pending, and remaining totals.</p></div></div>
            <span className="employee-count">{balancesQuery.data?.length ?? 0} balances</span></div>
          {canManage && <div className="leave-balance-filter"><label>Employee
            <select value={adjustmentDraft.employee} onChange={(event) => { setAdjustmentDraft({ ...adjustmentDraft, employee: event.target.value }); setLedgerPage(1); }}><option value="">All employees</option>
              {(directoryQuery.data?.employees ?? []).map((employee) => <option value={employee.id} key={employee.id}>{String(employee.first_name ?? "")} {String(employee.last_name ?? "")}</option>)}
            </select></label></div>}
          <LeaveBalancesTable rows={(balancesQuery.data ?? []).filter((item) => !adjustmentDraft.employee || item.employee === adjustmentDraft.employee)}
            canAdjust={canManage} onAdjust={(row) => { setActiveBalance(row); setAdjustmentDraft({ employee: row.employee, leave_type: row.leave_type, effective_date: localDate(new Date()), amount: "", reason: "" }); }} />
          <section className="employee-info-card leave-ledger-panel">
            <div className="employee-table-heading"><div className="employee-table-heading-title"><span className="employee-table-icon"><FileText size={16} /></span>
              <div><h2>Leave balance ledger</h2><p>Auditable allocations, accruals, usage, carry-forward, and adjustments.</p></div></div>
              <span className="employee-count">{ledgerQuery.data?.count ?? 0} entries</span></div>
            {ledgerQuery.isPending ? <div className="employee-state">Loading leave ledger…</div> : (
              <div className="employee-table-scroll"><table className="employee-table"><thead><tr>
                <th>EMPLOYEE</th><th>LEAVE TYPE</th><th>EFFECTIVE DATE</th><th>ENTRY</th><th>AMOUNT</th><th>REASON</th><th>RECORDED BY</th>
              </tr></thead><tbody>{(ledgerQuery.data?.results ?? []).filter(isRow).map((entry) => <tr key={entry.id}>
                <td>{String(entry.employee_name ?? "You")}</td><td>{String(entry.leave_type_name ?? "")}</td>
                <td>{formatDate(entry.effective_date)}</td><td>{statusLabel(entry.entry_type)}</td><td>{String(entry.amount)}</td>
                <td>{String(entry.reason ?? "—")}</td><td>{String(entry.actor_name ?? "System")}</td>
              </tr>)}</tbody></table>
                {ledgerQuery.data && ledgerQuery.data.results.length === 0 && <div className="employee-state compact">No leave ledger entries for this scope.</div>}
              </div>
            )}
            <Pagination count={ledgerQuery.data?.count ?? 0} page={ledgerPage} onPage={setLedgerPage} />
          </section>
        </section>
      )}

      {tab === "calendar" && (
        <section className="employee-table-card leave-calendar-panel">
          <div className="employee-table-heading"><div className="employee-table-heading-title"><span className="employee-table-icon"><CalendarDays size={16} /></span>
            <div><h2>Leave calendar</h2><p>Approved leave only. Leave type names respect organization privacy settings.</p></div></div>
            <div className="leave-calendar-controls">
              {canDashboard && <>
                <select aria-label="Filter calendar by department" value={calendarDepartment} onChange={(event) => { setCalendarDepartment(event.target.value); setCalendarPage(1); }}>
                  <option value="">All departments</option>{(directoryQuery.data?.departments ?? []).map((item) => <option key={item.id} value={item.id}>{String(item.name)}</option>)}
                </select>
                <select aria-label="Filter calendar by branch" value={calendarBranch} onChange={(event) => { setCalendarBranch(event.target.value); setCalendarPage(1); }}>
                  <option value="">All branches</option>{(directoryQuery.data?.branches ?? []).map((item) => <option key={item.id} value={item.id}>{String(item.name)}</option>)}
                </select>
              </>}
              <select aria-label="Calendar view" value={calendarMode} onChange={(event) => { setCalendarMode(event.target.value as "month" | "week" | "list"); setCalendarPage(1); }}><option value="month">Month</option><option value="week">Week</option><option value="list">List</option></select>
              <button type="button" className="employee-secondary-button compact-button" onClick={() => { setCalendarAnchor(new Date(calendarAnchor.getFullYear(), calendarAnchor.getMonth() - 1, 1)); setCalendarPage(1); }}>Previous</button>
              <strong>{new Intl.DateTimeFormat(undefined, { month: "long", year: "numeric" }).format(calendarAnchor)}</strong>
              <button type="button" className="employee-secondary-button compact-button" onClick={() => { setCalendarAnchor(new Date(calendarAnchor.getFullYear(), calendarAnchor.getMonth() + 1, 1)); setCalendarPage(1); }}>Next</button>
            </div>
          </div>
          {calendarQuery.isPending ? <div className="employee-state">Loading leave calendar…</div> : calendarMode === "list" ? (
            <LeaveCalendarList rows={calendarRows} />
          ) : <LeaveCalendarGrid rows={calendarRows} mode={calendarMode} anchor={calendarAnchor} />}
          {calendarQuery.error && <p className="employee-alert employee-alert-error">{calendarQuery.error.message}</p>}
          <Pagination count={calendarQuery.data?.count ?? 0} page={calendarPage} onPage={setCalendarPage} />
        </section>
      )}

      {tab === "settings" && canManage && (
        <div className="leave-settings-grid">
          <section className="employee-table-card">
            <div className="employee-table-heading"><div className="employee-table-heading-title"><span className="employee-table-icon"><Settings2 size={16} /></span>
              <div><h2>Leave types</h2><p>Configure entitlements, accrual, eligibility, and documentation requirements.</p></div></div>
              <button type="button" className="employee-primary-button" onClick={() => { setSelectedType(null); setTypeDraft({}); }}><Plus size={14} /> Add type</button>
            </div>
            <div className="employee-table-scroll"><table className="employee-table"><thead><tr><th>NAME</th><th>CODE</th><th>PAID</th><th>ENTITLEMENT</th><th>ACCRUAL</th><th>STATUS</th><th /></tr></thead>
              <tbody>{(typeQuery.data ?? []).map((item) => <tr key={item.id}><td>{item.name}</td><td>{item.code}</td><td>{item.is_paid ? "Yes" : "No"}</td>
                <td>{String(item.annual_entitlement)}</td><td>{String(item.accrual_method).replaceAll("_", " ")}</td><td>{statusLabel(item.status)}</td>
                <td><button className="employee-view-link" type="button" onClick={() => {
                  setSelectedType(item);
                  setTypeDraft(Object.fromEntries(Object.entries(item).map(([key, value]) => [
                    key,
                    Array.isArray(value) ? value.join(",") : value === null || value === undefined ? "" : String(value),
                  ])));
                }}>Edit</button></td></tr>)}</tbody></table></div>
          </section>

          <section className="employee-form-card">
            <div className="employee-form-card-heading"><div><h2>{selectedType ? "Edit leave type" : "Create leave type"}</h2><p>Statutory values are not preconfigured; use verified organization policy.</p></div></div>
            <form className="leave-type-form" onSubmit={(event) => void saveType(event)}>
              <FormInput label="Name" value={typeDraft.name ?? ""} onChange={(value) => setTypeDraft({ ...typeDraft, name: value })} required />
              <FormInput label="Code" value={typeDraft.code ?? ""} onChange={(value) => setTypeDraft({ ...typeDraft, code: value })} required />
              <FormInput label="Annual entitlement (days)" type="number" value={typeDraft.annual_entitlement ?? "0"} onChange={(value) => setTypeDraft({ ...typeDraft, annual_entitlement: value })} />
              <FormInput label="Maximum consecutive days" type="number" value={typeDraft.max_consecutive_days ?? ""} onChange={(value) => setTypeDraft({ ...typeDraft, max_consecutive_days: value })} />
              <label className="organization-field">Accrual method<select value={typeDraft.accrual_method ?? "annual_allocation"} onChange={(event) => setTypeDraft({ ...typeDraft, accrual_method: event.target.value })}>
                {accrualOptions.map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
              <label className="organization-field">Status<select value={typeDraft.status ?? "active"} onChange={(event) => setTypeDraft({ ...typeDraft, status: event.target.value })}><option value="active">Active</option><option value="inactive">Inactive</option></select></label>
              <FormInput label="Eligibility: minimum service days" type="number" value={typeDraft.eligibility_min_service_days ?? "0"} onChange={(value) => setTypeDraft({ ...typeDraft, eligibility_min_service_days: value })} />
              <FormInput label="Carry-forward limit" type="number" value={typeDraft.carry_forward_limit ?? "0"} onChange={(value) => setTypeDraft({ ...typeDraft, carry_forward_limit: value })} />
              <label className="organization-field is-wide">Eligible employment types <input value={typeDraft.eligible_employment_types ?? ""} onChange={(event) => setTypeDraft({ ...typeDraft, eligible_employment_types: event.target.value })} placeholder={employmentTypes.join(", ")} />
                <small className="leave-hint">Comma-separated codes; leave blank to include all types.</small></label>
              <label className="organization-field is-wide">Description<textarea value={typeDraft.description ?? ""} onChange={(event) => setTypeDraft({ ...typeDraft, description: event.target.value })} /></label>
              <div className="leave-checkbox-row is-wide">
                <CheckField label="Paid leave" checked={(typeDraft.is_paid ?? "true") === "true"} onChange={(checked) => setTypeDraft({ ...typeDraft, is_paid: String(checked) })} />
                <CheckField label="Carry forward" checked={typeDraft.carry_forward_enabled === "true"} onChange={(checked) => setTypeDraft({ ...typeDraft, carry_forward_enabled: String(checked) })} />
                <CheckField label="Supporting document required" checked={typeDraft.requires_document === "true"} onChange={(checked) => setTypeDraft({ ...typeDraft, requires_document: String(checked) })} />
                <CheckField label="Half-day allowed" checked={typeDraft.allow_half_day === "true"} onChange={(checked) => setTypeDraft({ ...typeDraft, allow_half_day: String(checked) })} />
              </div>
              <div className="organization-form-actions is-wide"><button className="employee-primary-button" type="submit">Save leave type</button>
                {selectedType && <button className="employee-secondary-button" type="button" onClick={() => { setSelectedType(null); setTypeDraft({}); }}>Cancel</button>}</div>
            </form>
          </section>

          <section className="employee-form-card">
            <div className="employee-form-card-heading"><div><h2>Leave-year policy</h2><p>Configure year boundaries, calendar privacy, and notices.</p></div></div>
            {policyQuery.data && <form className="leave-type-form" onSubmit={(event) => void savePolicy(event)}>
              <FormInput label="Leave year start month" type="number" value={policyDraft.leave_year_start_month ?? String(policyQuery.data.leave_year_start_month)} onChange={(value) => setPolicyDraft({ ...policyDraft, leave_year_start_month: value })} />
              <FormInput label="Leave year start day (1–28)" type="number" value={policyDraft.leave_year_start_day ?? String(policyQuery.data.leave_year_start_day)} onChange={(value) => setPolicyDraft({ ...policyDraft, leave_year_start_day: value })} />
              <FormInput label="Upcoming leave notice (days)" type="number" value={policyDraft.upcoming_notice_days ?? String(policyQuery.data.upcoming_notice_days)} onChange={(value) => setPolicyDraft({ ...policyDraft, upcoming_notice_days: value })} />
              <FormInput label="Low balance threshold" type="number" value={policyDraft.low_balance_threshold ?? String(policyQuery.data.low_balance_threshold ?? "")} onChange={(value) => setPolicyDraft({ ...policyDraft, low_balance_threshold: value })} />
              <div className="leave-checkbox-row is-wide">
                <CheckField label="Permit explicit self-approval" checked={(policyDraft.allow_self_approval ?? String(policyQuery.data.allow_self_approval)) === "true"} onChange={(checked) => setPolicyDraft({ ...policyDraft, allow_self_approval: String(checked) })} />
                <CheckField label="Show leave type in team calendar" checked={(policyDraft.calendar_show_leave_type ?? String(policyQuery.data.calendar_show_leave_type)) === "true"} onChange={(checked) => setPolicyDraft({ ...policyDraft, calendar_show_leave_type: String(checked) })} />
              </div>
              <div className="organization-form-actions is-wide"><button className="employee-primary-button" type="submit">Save leave policy</button></div>
            </form>}
            {policyQuery.error && <p className="employee-alert employee-alert-error">{policyQuery.error.message}</p>}
          </section>

          <section className="employee-table-card">
            <div className="employee-table-heading"><div className="employee-table-heading-title"><span className="employee-table-icon"><Users size={16} /></span>
              <div><h2>Approval workflow</h2><p>Steps run in sequence; configure a default chain or per-type overrides.</p></div></div></div>
            <form className="leave-workflow-form" onSubmit={(event) => void saveWorkflow(event)}>
              <label>Leave type override<select value={workflowDraft.leave_type} onChange={(event) => setWorkflowDraft({ ...workflowDraft, leave_type: event.target.value })}><option value="">Default workflow</option>
                {activeTypes.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
              <FormInput label="Sequence" type="number" value={workflowDraft.sequence} onChange={(value) => setWorkflowDraft({ ...workflowDraft, sequence: value })} />
              <label>Approver type<select value={workflowDraft.approver_type} onChange={(event) => setWorkflowDraft({ ...workflowDraft, approver_type: event.target.value })}><option value="manager">Employee's manager</option><option value="role">Organization role</option><option value="employee">Named employee</option></select></label>
              {workflowDraft.approver_type === "role" && <FormInput label="Role code" value={workflowDraft.approver_role_code} onChange={(value) => setWorkflowDraft({ ...workflowDraft, approver_role_code: value })} required />}
              {workflowDraft.approver_type === "employee" && <label>Approver employee<select required value={workflowDraft.approver_employee} onChange={(event) => setWorkflowDraft({ ...workflowDraft, approver_employee: event.target.value })}><option value="">Select</option>
                {(directoryQuery.data?.employees ?? []).map((employee) => <option key={employee.id} value={employee.id}>{String(employee.first_name ?? "")} {String(employee.last_name ?? "")}</option>)}</select></label>}
              <button className="employee-primary-button" type="submit"><Plus size={14} /> Add step</button>
            </form>
            <div className="employee-table-scroll"><table className="employee-table"><thead><tr><th>LEAVE TYPE</th><th>STEP</th><th>APPROVER</th><th>STATUS</th><th /></tr></thead>
              <tbody>{(workflowsQuery.data ?? []).map((step) => <tr key={step.id}><td>{String(step.leave_type_name ?? "Default")}</td><td>{String(step.sequence)}</td>
                <td>{String(step.approver_type === "role" ? step.approver_role_code : step.approver_employee_name ?? step.approver_type)}</td><td>{step.is_active ? "Active" : "Inactive"}</td>
                <td><button className="employee-view-link" type="button" onClick={() => void toggleWorkflow(step)}>{step.is_active ? "Deactivate" : "Activate"}</button></td></tr>)}</tbody></table></div>
          </section>
        </div>
      )}

      {tab === "reports" && (
        <section className="employee-table-card">
          <div className="employee-table-heading"><div className="employee-table-heading-title"><span className="employee-table-icon"><Download size={16} /></span>
            <div><h2>Leave reports</h2><p>Filter application history for utilization and annual reporting.</p></div></div>
            <button type="button" className="employee-secondary-button" onClick={() => void exportCsv()}><Download size={14} /> Export CSV</button></div>
          <div className="leave-report-filters">
            <label>From<input type="date" value={reportFrom} onChange={(event) => setReportFrom(event.target.value)} /></label>
            <label>To<input type="date" value={reportTo} onChange={(event) => setReportTo(event.target.value)} /></label>
            <label>Department<select value={reportDepartment} onChange={(event) => setReportDepartment(event.target.value)}><option value="">All departments</option>
              {(directoryQuery.data?.departments ?? []).map((item) => <option key={item.id} value={item.id}>{String(item.name)}</option>)}</select></label>
            <label>Branch<select value={reportBranch} onChange={(event) => setReportBranch(event.target.value)}><option value="">All branches</option>
              {(directoryQuery.data?.branches ?? []).map((item) => <option key={item.id} value={item.id}>{String(item.name)}</option>)}</select></label>
            <label>Leave type<select value={reportType} onChange={(event) => setReportType(event.target.value)}><option value="">All types</option>
              {activeTypes.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
          </div>
          <LeaveRequestTable rows={reportQuery.data ?? []} onCancel={() => undefined} onRespond={() => undefined} clarificationReply={{}} setClarificationReply={() => undefined} allowActions={false} />
          {reportQuery.error && <p className="employee-alert employee-alert-error">{reportQuery.error.message}</p>}
        </section>
      )}

      {activeBalance && (
        <div className="leave-modal-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setActiveBalance(null); }}>
          <section className="employee-form-card leave-adjustment-modal" role="dialog" aria-modal="true" aria-labelledby="leave-adjustment-title">
            <div className="employee-form-card-heading"><div><h2 id="leave-adjustment-title">Adjust leave balance</h2><p>{String(activeBalance.employee_name)} · {activeBalance.leave_type_name}</p></div>
              <button className="icon-button" type="button" aria-label="Close adjustment dialog" onClick={() => setActiveBalance(null)}><X size={15} /></button></div>
            <form className="leave-type-form" onSubmit={(event) => void saveAdjustment(event)}>
              <FormInput label="Effective date" type="date" value={adjustmentDraft.effective_date} onChange={(value) => setAdjustmentDraft({ ...adjustmentDraft, effective_date: value })} required />
              <FormInput label="Adjustment days (+/-)" type="number" value={adjustmentDraft.amount} onChange={(value) => setAdjustmentDraft({ ...adjustmentDraft, amount: value })} required />
              <label className="organization-field is-wide">Reason<textarea required value={adjustmentDraft.reason} onChange={(event) => setAdjustmentDraft({ ...adjustmentDraft, reason: event.target.value })} /></label>
              <div className="organization-form-actions is-wide"><button className="employee-primary-button" type="submit">Record adjustment</button><button className="employee-secondary-button" type="button" onClick={() => setActiveBalance(null)}>Cancel</button></div>
            </form>
          </section>
        </div>
      )}
    </section>
  );
}

function Metric({ title, value }: { title: string; value: unknown }) {
  return <article className="metric-card"><span className="metric-title">{title}</span><strong className="metric-value">{value === undefined ? "—" : String(value)}</strong></article>;
}

function FormInput({ label, type = "text", value, onChange, required = false }: {
  label: string; type?: string; value: string; onChange: (value: string) => void; required?: boolean;
}) {
  return <label className="organization-field">{label}<input type={type} required={required} min={type === "number" ? 0 : undefined} step={type === "number" ? "0.001" : undefined}
    value={value} onChange={(event) => onChange(event.target.value)} /></label>;
}

function CheckField({ label, checked, onChange }: { label: string; checked: boolean; onChange: (checked: boolean) => void }) {
  return <label className="leave-checkbox"><input type="checkbox" checked={checked} onChange={(event) => onChange(event.target.checked)} />{label}</label>;
}

function Pagination({ count, page, onPage }: { count: number; page: number; onPage: (value: number) => void }) {
  const pages = Math.max(1, Math.ceil(count / 25));
  return <div className="employee-pagination"><span>{count} total records · Page {page} of {pages}</span>
    <div><button type="button" disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</button>
      <button type="button" disabled={page >= pages} onClick={() => onPage(page + 1)}>Next</button></div></div>;
}

function LeaveRequestTable({ rows, onCancel, onRespond, clarificationReply, setClarificationReply, allowActions = true }: {
  rows: LeaveRequest[]; onCancel: (id: string) => void; onRespond: (id: string) => void;
  clarificationReply: Record<string, string>; setClarificationReply: (value: Record<string, string>) => void;
  allowActions?: boolean;
}) {
  const { apiFileRequest } = useAuth();
  const [documentError, setDocumentError] = useState("");
  async function downloadDocument(id: string) {
    setDocumentError("");
    try {
      const file = await apiFileRequest(`/api/v1/leave/requests/${encodeURIComponent(id)}/document/`);
      const url = URL.createObjectURL(file);
      const link = document.createElement("a");
      link.href = url;
      link.download = `leave-support-${id}`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (error) {
      setDocumentError(error instanceof Error ? error.message : "The document could not be downloaded.");
    }
  }
  return <>
    <div className="employee-table-scroll"><table className="employee-table"><thead><tr>
      <th>EMPLOYEE</th><th>LEAVE TYPE</th><th>DATES</th><th>DAYS</th><th>REASON</th><th>STATUS</th><th>HISTORY / ACTIONS</th>
    </tr></thead><tbody>{rows.map((item) => <tr key={item.id}>
      <td>{String(item.employee_name ?? "You")}<small className="leave-table-subtitle">{String(item.employee_number ?? "")}</small></td>
      <td>{String(item.leave_type_name ?? "—")}{item.half_day && <small className="leave-table-subtitle">{String(item.half_day_period)} half day</small>}</td>
      <td>{formatDate(item.start_date)} – {formatDate(item.end_date)}</td><td>{String(item.total_days ?? "—")}</td>
      <td className="leave-reason-cell">{String(item.reason ?? "")}</td>
      <td><span className={`employee-status-badge status-${String(item.status ?? "")}`}>{statusLabel(item.status)}</span></td>
      <td className="leave-request-actions">
        {allowActions && item.status === "pending" && item.employee_is_self === true && <button className="employee-view-link is-danger" type="button" onClick={() => onCancel(item.id)}>Cancel</button>}
        {allowActions && item.status === "clarification" && item.employee_is_self === true && <div className="leave-clarification-reply">
          <input aria-label="Clarification response" value={clarificationReply[item.id] ?? ""} onChange={(event) => setClarificationReply({ ...clarificationReply, [item.id]: event.target.value })} placeholder="Response…" />
          <button className="employee-view-link" type="button" onClick={() => onRespond(item.id)}>Send response</button></div>}
        {Array.isArray(item.approvals) && item.approvals.map((approval) => <small className="leave-approval-history" key={approval.id}>
          Step {String(approval.sequence)}: {statusLabel(approval.status)}
          {Array.isArray(approval.events) && approval.events.filter(isRow).map((event) => <span key={event.id}>{String(event.actor_name)} · {statusLabel(event.action)}: {String(event.comments ?? "")}</span>)}
        </small>)}
        {item.has_document === true && <button className="employee-view-link" type="button" onClick={() => void downloadDocument(item.id)}>Supporting document</button>}
      </td>
    </tr>)}</tbody></table>{rows.length === 0 && <div className="employee-state compact">No leave applications found.</div>}</div>
    {documentError && <p className="employee-alert employee-alert-error">{documentError}</p>}
  </>;
}

function LeaveBalancesTable({ rows, canAdjust, onAdjust }: { rows: Balance[]; canAdjust: boolean; onAdjust: (row: Balance) => void }) {
  return <div className="employee-table-scroll"><table className="employee-table"><thead><tr>
    <th>EMPLOYEE</th><th>LEAVE TYPE</th><th>ENTITLEMENT</th><th>ACCRUED</th><th>USED</th><th>PENDING</th><th>CARRIED</th><th>ADJUSTMENTS</th><th>REMAINING</th>{canAdjust && <th />}
  </tr></thead><tbody>{rows.map((row, index) => <tr key={`${row.employee}-${row.leave_type}-${index}`}>
    <td>{String(row.employee_name ?? "You")}</td><td>{row.leave_type_name}</td><td>{String(row.annual_entitlement ?? "0")}</td>
    <td>{String(row.accrued ?? "0")}</td><td>{String(row.used ?? "0")}</td><td>{String(row.pending ?? "0")}</td>
    <td>{String(row.carried_forward ?? "0")}</td><td>{String(row.adjustments ?? "0")}</td><td><strong>{String(row.remaining ?? "0")}</strong></td>
    {canAdjust && <td><button className="employee-view-link" type="button" onClick={() => onAdjust(row)}>Adjust</button></td>}
  </tr>)}</tbody></table>{rows.length === 0 && <div className="employee-state compact">No balance entries exist. HR can run the idempotent accrual job after configuring leave types.</div>}</div>;
}

function LeaveCalendarList({ rows }: { rows: RecordRow[] }) {
  return <div className="leave-calendar-list">{rows.map((row) => <article key={row.id}>
    <div><strong>{String(row.employee_name)}</strong><span>{String(row.leave_type ?? "Approved leave")} · {String(row.total_days)} days</span></div>
    <time>{formatDate(row.start_date)} – {formatDate(row.end_date)}</time>
    <small>{String(row.department ?? "Unassigned department")}{row.branch ? ` · ${String(row.branch)}` : ""}</small>
  </article>)}{rows.length === 0 && <div className="employee-state compact">No approved leave in this range.</div>}</div>;
}

function LeaveCalendarGrid({ rows, mode, anchor }: { rows: RecordRow[]; mode: "month" | "week"; anchor: Date }) {
  const days = useMemo(() => {
    const first = mode === "week"
      ? new Date(anchor.getFullYear(), anchor.getMonth(), anchor.getDate() - ((anchor.getDay() + 6) % 7))
      : new Date(anchor.getFullYear(), anchor.getMonth(), 1);
    if (mode === "month") first.setDate(first.getDate() - ((first.getDay() + 6) % 7));
    const count = mode === "week" ? 7 : 42;
    return Array.from({ length: count }, (_, index) => {
      const day = new Date(first);
      day.setDate(first.getDate() + index);
      return day;
    });
  }, [anchor, mode]);
  return <div className={`leave-calendar-grid ${mode === "week" ? "is-week" : ""}`}>
    {["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((day) => <div className="leave-calendar-weekday" key={day}>{day}</div>)}
    {days.map((day) => {
      const dateKey = localDate(day);
      const events = rows.filter((row) => Array.isArray(row.leave_dates) && row.leave_dates.includes(dateKey));
      const outsideMonth = mode === "month" && day.getMonth() !== anchor.getMonth();
      return <div className={`leave-calendar-day ${outsideMonth ? "is-outside" : ""}`} key={dateKey}>
        <time>{day.getDate()}</time>
        {events.map((event) => <div className="leave-calendar-event" key={String(event.id)} title={String(event.employee_name)}>
          <strong>{String(event.employee_name)}</strong><span>{String(event.leave_type ?? "Leave")}</span></div>)}
      </div>;
    })}
    {rows.length === 0 && <div className="leave-calendar-empty">No approved leave in this range.</div>}
  </div>;
}
