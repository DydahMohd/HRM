import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BarChart3,
  Check,
  ClipboardCheck,
  Download,
  Flag,
  MessageSquareText,
  Plus,
  Shield,
  Target,
  Users,
} from "lucide-react";
import { useMemo, useState, type FormEvent, type ReactNode } from "react";
import { useAuth } from "../auth/AuthContext";
import { isRecordValue } from "../../lib/apiClient";

type Tab =
  | "overview"
  | "cycles"
  | "approval-stages"
  | "approval-history"
  | "objectives"
  | "kpis"
  | "my-performance"
  | "reviews"
  | "feedback"
  | "competencies"
  | "competency-mappings"
  | "competency-assessments"
  | "plans"
  | "development"
  | "settings"
  | "reports"
  | "notifications"
  | "reminder-policy"
  | "evidence-policy";
type Row = Record<string, unknown> & { id: string };
type Page<T> = { count: number; results: T[] };
type FormField = {
  name: string;
  label: string;
  type?: "text" | "date" | "number" | "textarea" | "select";
  multiple?: boolean;
  options?: Array<{ value: string; label: string }>;
  required?: boolean;
};
type ResourceConfig = {
  endpoint: string;
  title: string;
  description: string;
  fields: FormField[];
  columns: string[];
  create: boolean;
  downloadable?: boolean;
};

const employeeOptionsEndpoint = "/api/v1/employees/?page_size=100";
const resourceConfigs: Partial<Record<Tab, ResourceConfig>> = {
  cycles: {
    endpoint: "/api/v1/performance/cycles/",
    title: "Review cycles",
    description: "Configure review periods, deadlines, eligible groups, and lifecycle. Configure executable approval stages separately.",
    create: true,
    columns: ["name", "starts_on", "ends_on", "minimum_360_responses", "status"],
    fields: [
      { name: "name", label: "Cycle name", required: true },
      { name: "description", label: "Description", type: "textarea" },
      { name: "cycle_type", label: "Cycle type", type: "select", options: ["annual", "semi_annual", "quarterly", "probation", "custom"].map((value) => ({ value, label: value.replaceAll("_", " ") })) },
      { name: "starts_on", label: "Start date", type: "date", required: true },
      { name: "ends_on", label: "End date", type: "date", required: true },
      { name: "review_deadline", label: "Review deadline", type: "date" },
      { name: "applicable_departments", label: "Applicable departments", type: "select", multiple: true },
      { name: "employee_groups", label: "Employee groups (JSON array)", type: "textarea" },
      { name: "self_weight", label: "Self-assessment weight (%)", type: "number" },
      { name: "manager_weight", label: "Manager review weight (%)", type: "number" },
      { name: "minimum_360_responses", label: "Minimum anonymous feedback responses", type: "number" },
    ],
  },
  "approval-stages": {
    endpoint: "/api/v1/performance/approval-stages/",
    title: "Approval workflow stages",
    description: "Stages run sequentially after cycle activation. Stages are locked once a cycle starts.",
    create: true,
    columns: ["cycle_name", "sequence", "name", "stage_type", "reviewer_name", "reviewer_role_code", "enabled"],
    fields: [
      { name: "cycle", label: "Draft or scheduled cycle", required: true },
      { name: "sequence", label: "Sequence number", type: "number", required: true },
      { name: "name", label: "Stage name", required: true },
      { name: "stage_type", label: "Stage type", type: "select", required: true, options: ["self_assessment", "line_manager", "department_head", "hr_review", "final_approval"].map((value) => ({ value, label: value.replaceAll("_", " ") })) },
      { name: "reviewer_employee", label: "Assigned reviewer (HR/final stages)" },
      { name: "reviewer_role_code", label: "Reviewer role code (HR/final stages)" },
      { name: "enabled", label: "Enabled", type: "select", options: [{ value: "true", label: "Enabled" }, { value: "false", label: "Disabled" }] },
    ],
  },
  "approval-history": {
    endpoint: "/api/v1/performance/approval-history/",
    title: "Approval history",
    description: "Immutable audit trail of stage submissions, decisions, comments, ratings, timestamps, and actors.",
    create: false,
    columns: ["assessment", "stage_name", "decision", "actor", "comment", "rating", "acted_at"],
    fields: [],
  },
  objectives: {
    endpoint: "/api/v1/performance/objectives/",
    title: "Objectives and goals",
    description: "Set measurable organizational, departmental, team, and employee objectives.",
    create: true,
    columns: ["title", "cycle_name", "employee_name", "due_date", "progress", "weight", "status"],
    fields: [
      { name: "cycle", label: "Review cycle", required: true },
      { name: "objective_type", label: "Objective scope", type: "select", options: ["organization", "department", "team", "individual"].map((value) => ({ value, label: value })) },
      { name: "employee", label: "Responsible employee" },
      { name: "department", label: "Department" },
      { name: "assigned_manager", label: "Assigned manager" },
      { name: "title", label: "Objective", required: true },
      { name: "description", label: "Description", type: "textarea" },
      { name: "parent", label: "Cascaded from objective" },
      { name: "priority", label: "Priority", type: "select", options: ["low", "medium", "high"].map((value) => ({ value, label: value })) },
      { name: "measurement_method", label: "Measurement method" },
      { name: "target_value", label: "Target value", type: "number" },
      { name: "starts_on", label: "Start date", type: "date" },
      { name: "due_date", label: "Target date", type: "date" },
      { name: "weight", label: "Weight (%)", type: "number" },
      { name: "progress", label: "Progress (%)", type: "number" },
    ],
  },
  kpis: {
    endpoint: "/api/v1/performance/kpis/",
    title: "KPI management",
    description: "Define organization-configured measures and transparent scoring methods.",
    create: true,
    columns: ["name", "objective_title", "target", "actual", "achievement", "calculation_method", "formula_explanation"],
    fields: [
      { name: "objective", label: "Objective", required: true },
      { name: "name", label: "KPI name", required: true },
      { name: "description", label: "Description", type: "textarea" },
      { name: "category", label: "KPI category" },
      { name: "unit", label: "Measurement unit" },
      { name: "target", label: "Target", type: "number", required: true },
      { name: "target_max", label: "Maximum target (range only)", type: "number" },
      { name: "actual", label: "Actual result", type: "number" },
      { name: "manual_score", label: "Manual score (manual KPIs only)", type: "number" },
      { name: "calculation_method", label: "Calculation method", type: "select", options: ["higher_is_better", "lower_is_better", "target_range", "percentage_completion", "manual"].map((value) => ({ value, label: value.replaceAll("_", " ") })) },
      { name: "measurement_frequency", label: "Measurement frequency" },
      { name: "data_source", label: "Data source" },
      { name: "effective_from", label: "Effective from", type: "date" },
      { name: "effective_to", label: "Effective to", type: "date" },
    ],
  },
  feedback: {
    endpoint: "/api/v1/performance/feedback/",
    title: "Continuous and 360-degree feedback",
    description: "Share confidential feedback and recognition within authorized visibility rules.",
    create: true,
    columns: ["recipient_name", "cycle_name", "kind", "message", "created_at"],
    fields: [
      { name: "cycle", label: "Review cycle", required: true },
      { name: "recipient", label: "Feedback recipient", required: true },
      { name: "kind", label: "Type", type: "select", options: ["peer", "manager", "recognition", "development"].map((value) => ({ value, label: value })) },
      { name: "message", label: "Feedback", type: "textarea", required: true },
      { name: "anonymous", label: "Anonymous feedback", type: "select", options: [{ value: "false", label: "No" }, { value: "true", label: "Yes" }] },
    ],
  },
  competencies: {
    endpoint: "/api/v1/performance/competencies/",
    title: "Competency framework",
    description: "Maintain role-relevant competencies and expected proficiency criteria.",
    create: true,
    columns: ["name", "category", "description"],
    fields: [
      { name: "name", label: "Competency", required: true },
      { name: "description", label: "Description", type: "textarea" },
      { name: "category", label: "Category", required: true },
    ],
  },
  "competency-assessments": {
    endpoint: "/api/v1/performance/competency-assessments/",
    title: "Competency assessments",
    description: "Assess position-relevant competencies during an employee's review.",
    create: true,
    columns: ["assessment", "competency", "rating", "comments"],
    fields: [
      { name: "assessment", label: "Performance assessment", required: true },
      { name: "competency", label: "Competency", required: true },
      { name: "rating", label: "Rating", type: "number", required: true },
      { name: "comments", label: "Assessment comments", type: "textarea" },
    ],
  },
  "competency-mappings": {
    endpoint: "/api/v1/performance/competency-mappings/",
    title: "Competency mapping",
    description: "Assign competency expectations to relevant departments, positions, or job grades.",
    create: true,
    columns: ["competency", "position", "department", "job_grade", "expected_rating"],
    fields: [
      { name: "competency", label: "Competency", required: true },
      { name: "position", label: "Position" },
      { name: "department", label: "Department" },
      { name: "job_grade", label: "Job grade" },
      { name: "expected_rating", label: "Expected rating", type: "number" },
    ],
  },
  plans: {
    endpoint: "/api/v1/performance/pips/",
    title: "Performance improvement plans",
    description: "Document performance gaps, support, actions, checkpoints, and outcomes.",
    create: true,
    columns: ["employee_name", "cycle_name", "title", "goals", "starts_on", "ends_on", "status"],
    fields: [
      { name: "employee", label: "Employee", required: true },
      { name: "cycle", label: "Review cycle", required: true },
      { name: "title", label: "Plan title", required: true },
      { name: "performance_gaps", label: "Identified performance gaps", type: "textarea" },
      { name: "goals", label: "Improvement goals (one per line)", type: "textarea", required: true },
      { name: "required_actions", label: "Required actions", type: "textarea" },
      { name: "support_required", label: "Support or training required", type: "textarea" },
      { name: "review_dates", label: "Review dates (JSON array)", type: "textarea" },
      { name: "starts_on", label: "Start date", type: "date", required: true },
      { name: "ends_on", label: "Completion deadline", type: "date", required: true },
    ],
  },
  development: {
    endpoint: "/api/v1/performance/development-recommendations/",
    title: "Development recommendations",
    description: "Record skills gaps, learning recommendations, and career development actions.",
    create: true,
    columns: ["employee_name", "cycle_name", "title", "category", "required_skills", "competency_gaps", "recommended_subjects", "priority", "suggested_completion_date", "status"],
    fields: [
      { name: "employee", label: "Employee", required: true },
      { name: "cycle", label: "Review cycle", required: true },
      { name: "title", label: "Title", required: true },
      { name: "description", label: "Details", type: "textarea" },
      { name: "category", label: "Recommendation category", type: "select", options: ["skill", "competency", "career", "leadership", "other"].map((value) => ({ value, label: value })) },
      { name: "required_skills", label: "Required skills (JSON array)", type: "textarea" },
      { name: "competency_gaps", label: "Competency gaps", type: "select", multiple: true },
      { name: "recommended_subjects", label: "Recommended training subjects (JSON array)", type: "textarea" },
      { name: "priority", label: "Priority", type: "select", options: ["low", "medium", "high", "critical"].map((value) => ({ value, label: value })) },
      { name: "suggested_completion_date", label: "Suggested completion date", type: "date" },
      { name: "resource_url", label: "Training or development resource URL" },
    ],
  },
  settings: {
    endpoint: "/api/v1/performance/rating-scales/",
    title: "Rating scales",
    description: "Configure organization-specific rating labels and score ranges.",
    create: true,
    columns: ["name", "minimum", "maximum", "levels"],
    fields: [
      { name: "name", label: "Scale name", required: true },
      { name: "minimum", label: "Minimum score", type: "number", required: true },
      { name: "maximum", label: "Maximum score", type: "number", required: true },
      { name: "levels", label: "Rating levels (JSON array)", type: "textarea" },
    ],
  },
  notifications: {
    endpoint: "/api/v1/performance/notifications/",
    title: "Notifications",
    description: "Performance cycle, review, and feedback notices for your account.",
    create: false,
    columns: ["category", "message", "delivery_status", "delivered_at", "created_at", "read_at"],
    fields: [],
  },
  "reminder-policy": {
    endpoint: "/api/v1/performance/reminder-policy/",
    title: "Reminder and escalation policy",
    description: "Configure idempotent in-app reminder offsets and overdue escalation timing.",
    create: true,
    columns: ["enabled", "self_reminder_days", "manager_reminder_days", "hr_reminder_days", "pip_review_reminder_days", "escalation_after_days", "notify_hr_on_escalation"],
    fields: [
      { name: "enabled", label: "Enabled", type: "select", options: [{ value: "true", label: "Yes" }, { value: "false", label: "No" }] },
      { name: "self_reminder_days", label: "Self reminders (JSON day offsets)", type: "textarea" },
      { name: "manager_reminder_days", label: "Manager reminders (JSON day offsets)", type: "textarea" },
      { name: "hr_reminder_days", label: "HR reminders (JSON day offsets)", type: "textarea" },
      { name: "pip_review_reminder_days", label: "PIP reminders (JSON day offsets)", type: "textarea" },
      { name: "escalation_after_days", label: "Escalate after overdue days", type: "number" },
      { name: "notify_hr_on_escalation", label: "Notify HR on escalation", type: "select", options: [{ value: "true", label: "Yes" }, { value: "false", label: "No" }] },
    ],
  },
  "evidence-policy": {
    endpoint: "/api/v1/performance/evidence-policy/",
    title: "Evidence retention and scanning policy",
    description: "Configure private-file extensions, size cap, scanning gate, and retention action.",
    create: true,
    columns: ["retention_days", "retention_action", "require_scanning", "allowed_extensions", "max_file_size_bytes"],
    fields: [
      { name: "retention_days", label: "Retention period in days (blank keeps indefinitely)", type: "number" },
      { name: "retention_action", label: "Retention action", type: "select", options: [{ value: "archive", label: "Archive" }, { value: "delete", label: "Delete file and retain audit metadata" }] },
      { name: "require_scanning", label: "Block download until scanner verifies files", type: "select", options: [{ value: "true", label: "Yes" }, { value: "false", label: "No" }] },
      { name: "allowed_extensions", label: "Allowed extensions (JSON array)", type: "textarea" },
      { name: "max_file_size_bytes", label: "Maximum file size in bytes (up to 10 MB)", type: "number" },
    ],
  },
};

const tabs: Array<{ id: Tab; label: string; icon: typeof BarChart3; managerOnly?: boolean }> = [
  { id: "overview", label: "Overview", icon: BarChart3 },
  { id: "cycles", label: "Review cycles", icon: ClipboardCheck, managerOnly: true },
  { id: "approval-stages", label: "Approval stages", icon: Check, managerOnly: true },
  { id: "approval-history", label: "Approval history", icon: ClipboardCheck, managerOnly: true },
  { id: "objectives", label: "Objectives", icon: Target },
  { id: "kpis", label: "KPIs", icon: BarChart3 },
  { id: "my-performance", label: "My performance", icon: Users },
  { id: "reviews", label: "Manager reviews", icon: Check },
  { id: "feedback", label: "Feedback", icon: MessageSquareText },
  { id: "competencies", label: "Competencies", icon: Shield, managerOnly: true },
  { id: "competency-mappings", label: "Competency mapping", icon: Target, managerOnly: true },
  { id: "competency-assessments", label: "Competency reviews", icon: ClipboardCheck },
  { id: "plans", label: "Improvement plans", icon: Flag },
  { id: "development", label: "Development", icon: Plus },
  { id: "settings", label: "Rating settings", icon: Shield, managerOnly: true },
  { id: "reminder-policy", label: "Reminder policy", icon: MessageSquareText, managerOnly: true },
  { id: "evidence-policy", label: "Evidence policy", icon: Shield, managerOnly: true },
  { id: "reports", label: "Reports", icon: Download, managerOnly: true },
  { id: "notifications", label: "Notifications", icon: MessageSquareText },
];

async function fetchPage<T>(
  apiRequest: ReturnType<typeof useAuth>["apiRequest"],
  endpoint: string,
  signal?: AbortSignal,
): Promise<Page<T>> {
  const result = await apiRequest(endpoint, { signal });
  if (!isRecordValue(result) || typeof result.count !== "number" || !Array.isArray(result.results)) {
    throw new Error("The performance service returned an invalid paginated response.");
  }
  return { count: result.count, results: result.results as T[] };
}

function display(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (Array.isArray(value)) return value.map(display).join(", ");
  if (isRecordValue(value)) return String(value.name ?? value.title ?? value.label ?? "—");
  return String(value).replaceAll("_", " ");
}

function columnValue(row: Row, column: string): unknown {
  const aliases: Record<string, string> = {
    employee: "employee_name",
    cycle: "cycle_name",
    objective: "objective_title",
    recipient: "recipient_name",
  };
  return row[column] ?? (aliases[column] ? row[aliases[column]] : undefined);
}

export function PerformancePage() {
  const { apiRequest, apiFileRequest, session } = useAuth();
  const client = useQueryClient();
  const roles = session?.user.roles ?? [];
  const canManage = roles.some((role) => ["HR Administrator", "HR Officer"].includes(role));
  const canReview = canManage || roles.includes("Department Manager") || roles.includes("Authorized Approver");
  const [tab, setTab] = useState<Tab>(canReview ? "overview" : "my-performance");
  const canCreateForScope = canManage
    || (tab === "objectives" && roles.includes("Department Manager"))
    || (tab === "plans" && roles.includes("Department Manager"))
    || tab === "feedback";
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState("");
  const [filters, setFilters] = useState({
    cycle: "",
    department: "",
    branch: "",
    position: "",
    employee: "",
    manager: "",
    status: "",
  });
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [creating, setCreating] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [selfAssessmentDraft, setSelfAssessmentDraft] = useState({ cycle: "" });
  const [reviewDrafts, setReviewDrafts] = useState<Record<string, { rating: string; comments: string }>>({});
  const [metricDrafts, setMetricDrafts] = useState<Record<string, string>>({});
  const [feedbackEmployee, setFeedbackEmployee] = useState("");
  const [feedbackCycle, setFeedbackCycle] = useState("");
  const [feedbackSummary, setFeedbackSummary] = useState<Record<string, unknown> | null>(null);
  const [evidenceDraft, setEvidenceDraft] = useState({
    employee: "",
    cycle: "",
    objective: "",
    caption: "",
    file: null as File | null,
  });
  const config = resourceConfigs[tab];
  const listQueryString = useMemo(() => {
    const params = new URLSearchParams({ page: String(page), page_size: "25" });
    if (search.trim()) params.set("search", search.trim());
    Object.entries(filters).forEach(([key, value]) => { if (value) params.set(key, value); });
    return params.toString();
  }, [page, search, filters]);
  const dashboardQueryString = useMemo(() => {
    const params = new URLSearchParams();
    Object.entries(filters).forEach(([key, value]) => { if (value) params.set(key, value); });
    return params.toString();
  }, [filters]);
  const filterQueriesEnabled = canReview && (tab === "overview" || tab === "reports");

  const dashboardQuery = useQuery({
    queryKey: ["performance-dashboard", dashboardQueryString],
    enabled: tab === "overview",
    queryFn: ({ signal }) => apiRequest(`/api/v1/performance/dashboard/?${dashboardQueryString}`, { signal }),
  });
  const listQuery = useQuery({
    queryKey: ["performance", tab, listQueryString],
    enabled: Boolean(config) || tab === "my-performance" || tab === "reviews",
    queryFn: ({ signal }) => fetchPage<Row>(
      apiRequest,
    `${config?.endpoint ?? "/api/v1/performance/assessments/"}?${listQueryString}`,
      signal,
    ),
  });
  const employeeQuery = useQuery({
    queryKey: ["performance-employees"],
    enabled: filterQueriesEnabled || Boolean(config?.fields.some((field) => ["employee", "recipient", "assigned_manager", "reviewer_employee"].includes(field.name))),
    queryFn: ({ signal }) => fetchPage<Row>(apiRequest, `${employeeOptionsEndpoint}&search=`, signal),
  });
  const cycleQuery = useQuery({
    queryKey: ["performance-cycles"],
    enabled: tab === "my-performance" || filterQueriesEnabled || Boolean(config?.fields.some((field) => field.name === "cycle")),
    queryFn: ({ signal }) => fetchPage<Row>(apiRequest, "/api/v1/performance/cycles/?page_size=100", signal),
  });
  const objectiveQuery = useQuery({
    queryKey: ["performance-objective-options"],
    enabled: Boolean(config?.fields.some((field) => ["objective", "parent"].includes(field.name))),
    queryFn: ({ signal }) => fetchPage<Row>(apiRequest, "/api/v1/performance/objectives/?page_size=100", signal),
  });
  const departmentQuery = useQuery({
    queryKey: ["performance-departments"],
    enabled: filterQueriesEnabled || Boolean(config?.fields.some((field) => ["department", "applicable_departments"].includes(field.name))),
    queryFn: ({ signal }) => fetchPage<Row>(apiRequest, "/api/v1/departments/?page_size=100", signal),
  });
  const assessmentQuery = useQuery({
    queryKey: ["performance-assessments"],
    enabled: Boolean(config?.fields.some((field) => field.name === "assessment")),
    queryFn: ({ signal }) => fetchPage<Row>(apiRequest, "/api/v1/performance/assessments/?page_size=100", signal),
  });
  const competencyQuery = useQuery({
    queryKey: ["performance-competencies"],
    enabled: Boolean(config?.fields.some((field) => field.name === "competency")),
    queryFn: ({ signal }) => fetchPage<Row>(apiRequest, "/api/v1/performance/competencies/?page_size=100", signal),
  });
  const evidenceQuery = useQuery({
    queryKey: ["performance-evidence"],
    enabled: tab === "objectives",
    queryFn: ({ signal }) => fetchPage<Row>(apiRequest, "/api/v1/performance/evidence/?page_size=25", signal),
  });
  const branchQuery = useQuery({
    queryKey: ["performance-branches"],
    enabled: filterQueriesEnabled,
    queryFn: ({ signal }) => fetchPage<Row>(apiRequest, "/api/v1/branches/?page_size=100", signal),
  });
  const positionQuery = useQuery({
    queryKey: ["performance-positions"],
    enabled: filterQueriesEnabled || Boolean(config?.fields.some((field) => field.name === "position")),
    queryFn: ({ signal }) => fetchPage<Row>(apiRequest, "/api/v1/positions/?page_size=100", signal),
  });
  const gradeQuery = useQuery({
    queryKey: ["performance-job-grades"],
    enabled: Boolean(config?.fields.some((field) => field.name === "job_grade")),
    queryFn: ({ signal }) => fetchPage<Row>(apiRequest, "/api/v1/job-grades/?page_size=100", signal),
  });

  async function submitCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!config) return;
    setError("");
    setNotice("");
    const body: Record<string, unknown> = Object.fromEntries(
      Object.entries(draft).filter(([, value]) => value !== ""),
    );
    if ("anonymous" in body) body.anonymous = body.anonymous === "true";
    if (typeof body.goals === "string") body.goals = body.goals.split(/\r?\n/).map((item) => item.trim()).filter(Boolean);
    if (typeof body.applicable_departments === "string") {
      body.applicable_departments = body.applicable_departments.split(",").filter(Boolean);
    }
    for (const field of [
      "levels", "employee_groups", "workflow", "review_dates", "required_skills",
      "recommended_subjects", "self_reminder_days", "manager_reminder_days",
      "hr_reminder_days", "pip_review_reminder_days", "allowed_extensions",
    ]) {
      if (typeof body[field] === "string" && body[field].trim()) {
        try {
          body[field] = JSON.parse(body[field] as string);
        } catch {
          setError(`${field.replaceAll("_", " ")} must be valid JSON.`);
          return;
        }
      }
    }
    if (typeof body.competency_gaps === "string") {
      body.competency_gaps = body.competency_gaps.split(",").filter(Boolean);
    }
    for (const field of [
      "weight", "target", "target_max", "actual", "manual_score", "target_value", "progress",
      "minimum_360_responses", "self_weight", "manager_weight", "sequence", "escalation_after_days",
      "retention_days", "max_file_size_bytes",
    ]) {
      if (typeof body[field] === "string" && body[field] !== "") body[field] = Number(body[field]);
    }
    for (const field of ["enabled", "require_scanning", "notify_hr_on_escalation"]) {
      if (typeof body[field] === "string") body[field] = body[field] === "true";
    }
    try {
      await apiRequest(editingId ? `${config.endpoint}${editingId}/` : config.endpoint, {
        method: editingId ? "PATCH" : "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      setDraft({});
      setEditingId(null);
      setCreating(false);
      setNotice(`${config.title} saved.`);
      await client.invalidateQueries({ queryKey: ["performance"] });
      await client.invalidateQueries({ queryKey: ["performance-dashboard"] });
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "The performance record could not be saved.");
    }
  }

  function beginEdit(row: Row) {
    if (!config) return;
    const values: Record<string, string> = {};
    for (const field of config.fields) {
      const value = row[field.name];
      if (Array.isArray(value)) {
        values[field.name] = field.type === "textarea" ? JSON.stringify(value) : value.map((item) => String(item)).join(",");
      } else if (typeof value === "boolean") {
        values[field.name] = String(value);
      } else if (value !== null && value !== undefined) {
        values[field.name] = typeof value === "object" ? JSON.stringify(value) : String(value);
      }
    }
    setDraft(values);
    setEditingId(row.id);
    setCreating(true);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  async function createSelfAssessment() {
    if (!selfAssessmentDraft.cycle) {
      setError("Select an active review cycle.");
      return;
    }
    setError("");
    try {
      await apiRequest("/api/v1/performance/assessments/create-self/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cycle: selfAssessmentDraft.cycle }),
      });
      setNotice("Self-assessment created.");
      setSelfAssessmentDraft({ cycle: "" });
      await client.invalidateQueries({ queryKey: ["performance", "my-performance"] });
    } catch (createError) {
      setError(createError instanceof Error ? createError.message : "The self-assessment could not be created.");
    }
  }

  async function submitSelfAssessment(row: Row) {
    const values = reviewDrafts[row.id] ?? { rating: "", comments: "" };
    setError("");
    try {
      await apiRequest(`/api/v1/performance/assessments/${row.id}/submit-self/`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ self_rating: values.rating, self_assessment: values.comments }),
      });
      setNotice("Self-assessment submitted.");
      await client.invalidateQueries({ queryKey: ["performance", "my-performance"] });
    } catch (submitError) {
      setError(submitError instanceof Error ? submitError.message : "The self-assessment could not be submitted.");
    }
  }

  async function submitManagerReview(row: Row) {
    const values = reviewDrafts[row.id] ?? { rating: "", comments: "" };
    setError("");
    try {
      await apiRequest(`/api/v1/performance/assessments/${row.id}/manager-review/`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ manager_rating: values.rating, manager_review: values.comments }),
      });
      setNotice("Manager review submitted.");
      await client.invalidateQueries({ queryKey: ["performance", "reviews"] });
      await client.invalidateQueries({ queryKey: ["performance-dashboard"] });
    } catch (reviewError) {
      setError(reviewError instanceof Error ? reviewError.message : "The manager review could not be submitted.");
    }
  }

  async function loadFeedbackSummary() {
    if (!feedbackEmployee || !feedbackCycle) {
      setError("Choose an employee and review cycle.");
      return;
    }
    setError("");
    setFeedbackSummary(null);
    try {
      const result = await apiRequest(
        `/api/v1/performance/feedback/360-summary/?employee=${encodeURIComponent(feedbackEmployee)}&cycle=${encodeURIComponent(feedbackCycle)}`,
      );
      if (!isRecordValue(result)) throw new Error("The feedback summary response was invalid.");
      setFeedbackSummary(result);
    } catch (summaryError) {
      setError(summaryError instanceof Error ? summaryError.message : "The feedback summary could not be loaded.");
    }
  }

  async function uploadEvidence(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formElement = event.currentTarget;
    if (!evidenceDraft.file || !evidenceDraft.employee || !evidenceDraft.cycle) {
      setError("Choose an employee, review cycle, and evidence file.");
      return;
    }
    const form = new FormData();
    form.append("employee", evidenceDraft.employee);
    form.append("cycle", evidenceDraft.cycle);
    form.append("caption", evidenceDraft.caption);
    if (evidenceDraft.objective) form.append("objective", evidenceDraft.objective);
    form.append("file", evidenceDraft.file);
    setError("");
    try {
      await apiRequest("/api/v1/performance/evidence/", { method: "POST", body: form });
      setNotice("Evidence uploaded to private storage.");
      setEvidenceDraft({ employee: "", cycle: "", objective: "", caption: "", file: null });
      formElement.reset();
      await client.invalidateQueries({ queryKey: ["performance-evidence"] });
    } catch (uploadError) {
      setError(uploadError instanceof Error ? uploadError.message : "The evidence file could not be uploaded.");
    }
  }

  async function downloadEvidence(row: Row) {
    if (typeof row.download_url !== "string") return;
    try {
      const file = await apiFileRequest(row.download_url);
      const url = URL.createObjectURL(file);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = typeof row.caption === "string" && row.caption ? row.caption : "performance-evidence";
      anchor.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (downloadError) {
      setError(downloadError instanceof Error ? downloadError.message : "The evidence file could not be downloaded.");
    }
  }

  async function recordAction(endpoint: string, method = "POST", body: Record<string, unknown> = {}) {
    setError("");
    setNotice("");
    try {
      await apiRequest(endpoint, {
        method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      setNotice("Performance workflow updated.");
      await client.invalidateQueries({ queryKey: ["performance"] });
      await client.invalidateQueries({ queryKey: ["performance-dashboard"] });
    } catch (actionError) {
      setError(actionError instanceof Error ? actionError.message : "The requested workflow action failed.");
    }
  }

  async function updateMetric(endpoint: string, field: string, rowId: string) {
    const raw = metricDrafts[rowId];
    if (raw === undefined || raw.trim() === "" || !Number.isFinite(Number(raw))) {
      setError("Enter a valid numeric result before saving.");
      return;
    }
    setError("");
    try {
      await apiRequest(endpoint, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ [field]: Number(raw) }),
      });
      setNotice("Performance progress updated.");
      await client.invalidateQueries({ queryKey: ["performance"] });
      await client.invalidateQueries({ queryKey: ["performance-dashboard"] });
    } catch (updateError) {
      setError(updateError instanceof Error ? updateError.message : "The performance progress could not be updated.");
    }
  }

  async function downloadReport() {
    setError("");
    try {
      const file = await apiFileRequest(`/api/v1/performance/reports/?${listQueryString}`);
      const url = URL.createObjectURL(file);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = "performance-report.csv";
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (downloadError) {
      setError(downloadError instanceof Error ? downloadError.message : "The report could not be downloaded.");
    }
  }

  const dashboard = isRecordValue(dashboardQuery.data)
    ? isRecordValue(dashboardQuery.data.metrics) ? dashboardQuery.data.metrics : dashboardQuery.data
    : {};
  const departmentStats = Array.isArray(dashboard.department_performance)
    ? dashboard.department_performance.filter(isRecordValue)
    : [];
  const kpiTrends = Array.isArray(dashboard.kpi_achievement_trends)
    ? dashboard.kpi_achievement_trends.filter(isRecordValue)
    : [];
  const resourceRows = listQuery.data?.results ?? [];
  const employeeOptions = (employeeQuery.data?.results ?? []).map((employee) => ({
    value: employee.id,
    label: `${display(employee.employee_number)} · ${display(employee.first_name)} ${display(employee.last_name)}`,
  }));
  const cycleOptions = (cycleQuery.data?.results ?? [])
    .map((cycle) => ({ value: cycle.id, label: display(cycle.name) }));
  const activeCycleOptions = (cycleQuery.data?.results ?? [])
    .filter((cycle) => cycle.status === "active")
    .map((cycle) => ({ value: cycle.id, label: display(cycle.name) }));
  const objectiveOptions = (objectiveQuery.data?.results ?? []).map((objective) => ({ value: objective.id, label: display(objective.title) }));
  const departmentOptions = (departmentQuery.data?.results ?? []).map((department) => ({ value: department.id, label: display(department.name) }));
  const branchOptions = (branchQuery.data?.results ?? []).map((branch) => ({ value: branch.id, label: display(branch.name) }));
  const positionOptions = (positionQuery.data?.results ?? []).map((position) => ({ value: position.id, label: display(position.title) }));
  const assessmentOptions = (assessmentQuery.data?.results ?? []).map((assessment) => ({ value: assessment.id, label: `${display(assessment.employee_name)} · ${display(assessment.cycle_name)}` }));
  const competencyOptions = (competencyQuery.data?.results ?? []).map((competency) => ({ value: competency.id, label: display(competency.name) }));
  const gradeOptions = (gradeQuery.data?.results ?? []).map((grade) => ({ value: grade.id, label: display(grade.name) }));

  function fieldOptions(field: FormField) {
    if (field.name === "employee" || field.name === "recipient" || field.name === "assigned_manager") {
      return employeeOptions;
    }
    if (field.name === "department" || field.name === "applicable_departments") return departmentOptions;
    if (field.name === "cycle") return cycleOptions;
    if (field.name === "objective" || field.name === "parent") return objectiveOptions;
    if (field.name === "assessment") return assessmentOptions;
    if (field.name === "competency") return competencyOptions;
    if (field.name === "position") return positionOptions;
    if (field.name === "job_grade") return gradeOptions;
    return field.options ?? [];
  }

  return (
    <section className="payroll-page performance-page">
      <div className="page-heading">
        <div>
          <div className="eyebrow">PEOPLE DEVELOPMENT</div>
          <h1>Performance Management</h1>
          <p className="page-subtitle">Goals, reviews, feedback, and development in one confidential workspace.</p>
        </div>
        {tab === "reports" && canManage && (
          <button className="employee-secondary-button" type="button" onClick={() => void downloadReport()}>
            <Download size={15} /> Export CSV
          </button>
        )}
        {canReview && (tab === "overview" || tab === "reports") && (
          <div className="performance-filter-grid" aria-label="Performance filters">
            {([
              ["cycle", "Review cycle", cycleOptions],
              ["department", "Department", departmentOptions],
              ["branch", "Branch", branchOptions],
              ["position", "Position", positionOptions],
              ["employee", "Employee", employeeOptions],
              ["manager", "Manager", employeeOptions],
              ["status", "Review status", ["draft", "self_submitted", "manager_review", "completed", "revision_requested"].map((value) => ({ value, label: value.replaceAll("_", " ") }))],
            ] as Array<[keyof typeof filters, string, Array<{ value: string; label: string }>] >).map(([field, label, options]) => (
              <label key={field}>{label}
                <select value={filters[field]} onChange={(event) => setFilters((current) => ({ ...current, [field]: event.target.value }))}>
                  <option value="">All</option>
                  {options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
                </select>
              </label>
            ))}
          </div>
        )}
      </div>
      <nav className="leave-tabs" aria-label="Performance sections">
        {tabs.filter((item) => !item.managerOnly || canReview).map(({ id, label, icon: Icon }) => (
          <button
            className={`leave-tab ${tab === id ? "is-active" : ""}`}
            key={id}
            type="button"
            aria-current={tab === id ? "page" : undefined}
            onClick={() => { setTab(id); setPage(1); setSearch(""); setCreating(false); }}
          >
            <Icon size={15} /> {label}
          </button>
        ))}
      </nav>
      {notice && <p className="auth-success" role="status">{notice}</p>}
      {error && <p className="auth-error" role="alert">{error}</p>}

      {tab === "feedback" && (
        <section className="panel performance-feedback-summary">
          <div className="panel-heading"><div><h2>360-degree feedback summary</h2><p>Anonymous results are withheld until the cycle's minimum response threshold is met.</p></div></div>
          <div className="performance-inline-create">
            <select aria-label="Feedback employee" value={feedbackEmployee} onChange={(event) => setFeedbackEmployee(event.target.value)}>
              <option value="">Select employee</option>
              {employeeOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
            </select>
            <select aria-label="Feedback cycle" value={feedbackCycle} onChange={(event) => setFeedbackCycle(event.target.value)}>
              <option value="">Select cycle</option>
              {cycleOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
            </select>
            <button className="employee-secondary-button" type="button" onClick={() => void loadFeedbackSummary()}>View summary</button>
          </div>
          {feedbackSummary && (
            feedbackSummary.published === true ? (
              <div className="performance-feedback-results">
                <p>{display(feedbackSummary.response_count)} anonymous responses</p>
                {Array.isArray(feedbackSummary.feedback) && feedbackSummary.feedback.filter(isRecordValue).map((item, index) => (
                  <article className="performance-feedback-item" key={index}>
                    <strong>{display(item.kind)}</strong>
                    <p>{display(item.message)}</p>
                  </article>
                ))}
              </div>
            ) : <p className="employee-state">Anonymous feedback is withheld until at least {display(feedbackSummary.minimum_required)} responses have been received.</p>
          )}
        </section>
      )}

      {tab === "overview" && (
        <div className="performance-dashboard">
          {dashboardQuery.isLoading ? <p className="employee-state">Loading performance metrics…</p> : dashboardQuery.isError ? (
            <p className="employee-state" role="alert">{dashboardQuery.error.message}</p>
          ) : Object.keys(dashboard).length ? (
            <div className="leave-stats-grid">
              {Object.entries(dashboard).filter(([, value]) => typeof value === "number" || typeof value === "string").slice(0, 12).map(([key, value]) => (
                <article className="leave-stat-card" key={key}>
                  <span>{key.replaceAll("_", " ")}</span>
                  <strong>{display(value)}</strong>
                </article>
              ))}
            </div>
          ) : <p className="employee-state">No performance metrics are available yet.</p>}
          {(departmentStats.length > 0 || kpiTrends.length > 0) && (
            <div className="performance-dashboard-breakdowns">
              {departmentStats.length > 0 && (
                <div className="employee-table-card">
                  <div className="employee-table-heading"><div className="employee-table-heading-title"><h2>Department performance</h2></div></div>
                  <div className="employee-table-scroll"><table className="employee-table"><thead><tr><th>DEPARTMENT</th><th>COMPLETED REVIEWS</th><th>AVERAGE RATING</th></tr></thead><tbody>
                    {departmentStats.map((item, index) => <tr key={index}><td>{display(item.employee__department__name)}</td><td>{display(item.reviews)}</td><td>{display(item.average_rating)}</td></tr>)}
                  </tbody></table></div>
                </div>
              )}
              {kpiTrends.length > 0 && (
                <div className="employee-table-card">
                  <div className="employee-table-heading"><div className="employee-table-heading-title"><h2>KPI achievement by cycle</h2></div></div>
                  <div className="employee-table-scroll"><table className="employee-table"><thead><tr><th>CYCLE</th><th>MEASURED KPIS</th><th>AVERAGE ACHIEVEMENT</th></tr></thead><tbody>
                    {kpiTrends.map((item, index) => <tr key={index}><td>{display(item.objective__cycle__name)}</td><td>{display(item.measured)}</td><td>{display(item.average_achievement)}%</td></tr>)}
                  </tbody></table></div>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {tab === "my-performance" && (
        <section className="panel">
          <div className="panel-heading">
            <div><h2>My assessments</h2><p>Review assigned goals and submit assessments. Submitted records retain revision history.</p></div>
            <div className="performance-inline-create">
              <select aria-label="Review cycle" value={selfAssessmentDraft.cycle} onChange={(event) => setSelfAssessmentDraft({ cycle: event.target.value })}>
                <option value="">Select review cycle</option>
                {activeCycleOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
              </select>
              <button className="employee-primary-button" type="button" disabled={!selfAssessmentDraft.cycle} onClick={() => void createSelfAssessment()}>Start self-assessment</button>
            </div>
          </div>
          <PerformanceRows
            rows={resourceRows}
            columns={["cycle_name", "status", "self_rating", "manager_rating", "overall_rating", "submitted_at", "reviewed_at"]}
            loading={listQuery.isLoading}
            error={listQuery.error?.message}
            actions={(row) => row.is_self === true && ["draft", "revision_requested"].includes(String(row.status)) ? (
              <div className="performance-row-form">
                <input aria-label="Self rating" type="number" min="1" max="5" step="0.01" placeholder="Rating (1–5)" value={reviewDrafts[row.id]?.rating ?? ""} onChange={(event) => setReviewDrafts((value) => ({ ...value, [row.id]: { rating: event.target.value, comments: value[row.id]?.comments ?? "" } }))} />
                <textarea aria-label="Self-assessment" placeholder="Achievements, challenges, development needs…" value={reviewDrafts[row.id]?.comments ?? ""} onChange={(event) => setReviewDrafts((value) => ({ ...value, [row.id]: { rating: value[row.id]?.rating ?? "", comments: event.target.value } }))} />
                <button className="employee-secondary-button" type="button" onClick={() => void submitSelfAssessment(row)}>Submit assessment</button>
              </div>
            ) : null}
          />
        </section>
      )}

      {tab === "reviews" && (
        <section className="panel">
          <div className="panel-heading"><div><h2>Manager reviews</h2><p>Review employees only within your authorized reporting scope.</p></div></div>
          <PerformanceRows
            rows={resourceRows}
            columns={["employee_name", "cycle_name", "status", "manager_rating", "overall_rating", "reviewed_at"]}
            loading={listQuery.isLoading}
            error={listQuery.error?.message}
            actions={(row) => row.status === "self_submitted" ? (
              <div className="performance-row-form">
                <input aria-label="Manager rating" type="number" min="1" max="5" step="0.01" placeholder="Rating (1–5)" value={reviewDrafts[row.id]?.rating ?? ""} onChange={(event) => setReviewDrafts((value) => ({ ...value, [row.id]: { rating: event.target.value, comments: value[row.id]?.comments ?? "" } }))} />
                <textarea aria-label="Manager review" placeholder="Manager comments" value={reviewDrafts[row.id]?.comments ?? ""} onChange={(event) => setReviewDrafts((value) => ({ ...value, [row.id]: { rating: value[row.id]?.rating ?? "", comments: event.target.value } }))} />
                <div className="recruitment-actions">
                  <button className="employee-secondary-button" type="button" onClick={() => void submitManagerReview(row)}>Complete review</button>
                  <button className="employee-secondary-button" type="button" onClick={() => void recordAction(`/api/v1/performance/assessments/${row.id}/request-revision/`, "POST", { reason: reviewDrafts[row.id]?.comments ?? "" })}>Request revision</button>
                </div>
              </div>
            ) : null}
          />
        </section>
      )}

      {config && (
        <section className="panel">
          <div className="panel-heading">
            <div><h2>{config.title}</h2><p>{config.description}</p></div>
                {config.create && (canManage || canCreateForScope) && (
              <button className="employee-primary-button" type="button" onClick={() => setCreating((value) => !value)}>
                <Plus size={15} /> {creating ? "Cancel" : editingId ? "Edit" : "Add"}
              </button>
            )}
          </div>
          {creating && (
            <form className="organization-form performance-form" onSubmit={(event) => void submitCreate(event)}>
              <div className="organization-form-grid">
                {config.fields.map((field) => {
                  const options = fieldOptions(field);
                  return (
                    <label className={field.type === "textarea" ? "performance-field-wide" : ""} key={field.name}>
                      {field.label}
                      {field.type === "textarea" ? (
                        <textarea required={field.required} rows={3} value={draft[field.name] ?? ""} onChange={(event) => setDraft((current) => ({ ...current, [field.name]: event.target.value }))} />
                      ) : field.type === "select" || ["employee", "recipient", "assigned_manager", "reviewer_employee", "department", "applicable_departments", "cycle", "objective", "parent", "assessment", "competency", "position", "job_grade"].includes(field.name) ? (
                        <select
                          required={field.required}
                          multiple={field.multiple}
                          value={field.multiple ? (draft[field.name] ?? "").split(",").filter(Boolean) : draft[field.name] ?? ""}
                          onChange={(event) => setDraft((current) => ({
                            ...current,
                            [field.name]: field.multiple
                              ? Array.from(event.target.selectedOptions).map((option) => option.value).join(",")
                              : event.target.value,
                          }))}
                        >
                          {!field.multiple && <option value="">Select…</option>}
                          {options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
                        </select>
                      ) : (
                        <input
                          required={field.required}
                          type={field.type ?? (["weight", "target", "target_value", "expected_level"].includes(field.name) ? "number" : "text")}
                          step={field.type === "number" || ["weight", "target", "target_value"].includes(field.name) ? "any" : undefined}
                          value={draft[field.name] ?? ""}
                          onChange={(event) => setDraft((current) => ({ ...current, [field.name]: event.target.value }))}
                        />
                      )}
                    </label>
                  );
                })}
              </div>
              <div className="organization-form-actions">
                <button className="employee-primary-button" type="submit">{editingId ? "Save changes" : "Save"}</button>
                <button className="employee-secondary-button" type="button" onClick={() => { setCreating(false); setEditingId(null); setDraft({}); }}>Cancel</button>
              </div>
            </form>
          )}
          <div className="performance-filters">
            <input aria-label="Search performance records" placeholder="Search records…" value={search} onChange={(event) => { setSearch(event.target.value); setPage(1); }} />
          </div>
          <PerformanceRows
            rows={resourceRows}
            columns={config.columns}
            loading={listQuery.isLoading}
            error={listQuery.error?.message}
            actions={(row) => config.endpoint.includes("/pips/") && row.status === "draft" ? (
              <button className="employee-secondary-button" type="button" onClick={() => void recordAction(`/api/v1/performance/pips/${row.id}/submit/`, "POST", { note: "Submitted for HR review." })}>Submit for approval</button>
            ) : config.endpoint.includes("/pips/") && row.status === "pending_approval" && canManage ? (
              <button className="employee-secondary-button" type="button" onClick={() => void recordAction(`/api/v1/performance/pips/${row.id}/approve/`, "POST", { note: "Reviewed and approved with documented support." })}>Approve plan</button>
            ) : config.endpoint.includes("/pips/") && ["active", "under_review", "extended"].includes(String(row.status)) && canManage ? (
              <div className="performance-row-form">
                <input aria-label="PIP extension date" type="date" value={metricDrafts[row.id] ?? ""} onChange={(event) => setMetricDrafts((value) => ({ ...value, [row.id]: event.target.value }))} />
                <textarea aria-label="PIP decision reason" placeholder="Document reason or outcome" value={reviewDrafts[row.id]?.comments ?? ""} onChange={(event) => setReviewDrafts((value) => ({ ...value, [row.id]: { rating: value[row.id]?.rating ?? "", comments: event.target.value } }))} />
                <div className="recruitment-actions">
                  <button className="employee-secondary-button" type="button" onClick={() => void recordAction(`/api/v1/performance/pips/${row.id}/update-status/`, "POST", { status: "extended", ends_on: metricDrafts[row.id], note: reviewDrafts[row.id]?.comments ?? "" })}>Extend</button>
                  <button className="employee-secondary-button" type="button" onClick={() => void recordAction(`/api/v1/performance/pips/${row.id}/update-status/`, "POST", { status: "completed", note: reviewDrafts[row.id]?.comments ?? "" })}>Complete</button>
                  <button className="employee-secondary-button" type="button" onClick={() => void recordAction(`/api/v1/performance/pips/${row.id}/update-status/`, "POST", { status: "unsuccessful", note: reviewDrafts[row.id]?.comments ?? "" })}>Unsuccessful</button>
                </div>
              </div>
            ) : config.endpoint.includes("cycles") && canManage && ["draft", "scheduled", "active", "closed", "completed"].includes(String(row.status)) ? (
              <button className="employee-secondary-button" type="button" onClick={() => void recordAction(`/api/v1/performance/cycles/${row.id}/${row.status === "draft" ? "schedule" : row.status === "scheduled" ? "activate" : row.status === "active" ? "close" : row.status === "closed" ? "complete" : "archive"}/`)}>
                {row.status === "draft" ? "Schedule" : row.status === "scheduled" ? "Activate" : row.status === "active" ? "Close" : row.status === "closed" ? "Complete" : "Archive"}
              </button>
            ) : config.endpoint.includes("notifications") && !row.read_at ? (
              <button className="employee-secondary-button" type="button" onClick={() => void recordAction(`/api/v1/performance/notifications/${row.id}/read/`)}>Mark read</button>
            ) : config.endpoint.includes("objectives") && (canManage || row.is_self === true) ? (
              <div className="performance-row-form">
                <input aria-label="Objective progress percentage" type="number" min="0" max="100" step="0.01" placeholder={`Progress: ${display(row.progress)}%`} value={metricDrafts[row.id] ?? ""} onChange={(event) => setMetricDrafts((value) => ({ ...value, [row.id]: event.target.value }))} />
                <button className="employee-secondary-button" type="button" onClick={() => void updateMetric(`/api/v1/performance/objectives/${row.id}/`, "progress", row.id)}>Save progress</button>
              </div>
            ) : config.endpoint.includes("kpis") && canManage ? (
              <div className="performance-row-form">
                <input aria-label="KPI actual result" type="number" step="any" placeholder={`Actual: ${display(row.actual)}`} value={metricDrafts[row.id] ?? ""} onChange={(event) => setMetricDrafts((value) => ({ ...value, [row.id]: event.target.value }))} />
                <button className="employee-secondary-button" type="button" onClick={() => void updateMetric(`/api/v1/performance/kpis/${row.id}/`, "actual", row.id)}>Save actual</button>
              </div>
            ) : config.endpoint.includes("approval-stages") && canManage ? (
              <button
                className="employee-secondary-button"
                type="button"
                disabled={!["draft", "scheduled"].includes(String(row.cycle_status))}
                onClick={() => void recordAction(`/api/v1/performance/approval-stages/${row.id}/`, "PATCH", { enabled: row.enabled !== true })}
              >{row.enabled === true ? "Disable stage" : "Enable stage"}</button>
            ) : config.endpoint.includes("development-recommendations") && canManage && ["recommended", "under_review"].includes(String(row.status)) ? (
              <div className="performance-row-form">
                <textarea aria-label="Recommendation review comment" placeholder="Document review decision" value={reviewDrafts[row.id]?.comments ?? ""} onChange={(event) => setReviewDrafts((value) => ({ ...value, [row.id]: { rating: value[row.id]?.rating ?? "", comments: event.target.value } }))} />
                <div className="recruitment-actions">
                  <button className="employee-secondary-button" type="button" onClick={() => void recordAction(`/api/v1/performance/development-recommendations/${row.id}/review/`, "POST", { status: "approved", comment: reviewDrafts[row.id]?.comments ?? "" })}>Approve for future integration</button>
                  <button className="employee-secondary-button" type="button" onClick={() => void recordAction(`/api/v1/performance/development-recommendations/${row.id}/review/`, "POST", { status: "deferred", comment: reviewDrafts[row.id]?.comments ?? "" })}>Defer</button>
                </div>
              </div>
            ) : config.endpoint.includes("-policy/") && canManage ? (
              <button className="employee-secondary-button" type="button" onClick={() => beginEdit(row)}>Edit policy</button>
            ) : null}
          />
          {tab === "objectives" && (
            <section className="performance-evidence-section">
              <div className="panel-heading"><div><h2>Objective evidence</h2><p>Evidence is private and can only be downloaded through authorized access.</p></div></div>
              <form className="organization-form performance-form" onSubmit={(event) => void uploadEvidence(event)}>
                <div className="organization-form-grid">
                  <label>Employee<select required value={evidenceDraft.employee} onChange={(event) => setEvidenceDraft((current) => ({ ...current, employee: event.target.value }))}>
                    <option value="">Select…</option>{employeeOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
                  </select></label>
                  <label>Cycle<select required value={evidenceDraft.cycle} onChange={(event) => setEvidenceDraft((current) => ({ ...current, cycle: event.target.value }))}>
                    <option value="">Select…</option>{cycleOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
                  </select></label>
                  <label>Objective<select value={evidenceDraft.objective} onChange={(event) => setEvidenceDraft((current) => ({ ...current, objective: event.target.value }))}>
                    <option value="">Optional</option>{objectiveOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
                  </select></label>
                  <label>Caption<input value={evidenceDraft.caption} onChange={(event) => setEvidenceDraft((current) => ({ ...current, caption: event.target.value }))} /></label>
                  <label>Evidence file<input required type="file" accept=".pdf,.png,.jpg,.jpeg" onChange={(event) => setEvidenceDraft((current) => ({ ...current, file: event.target.files?.[0] ?? null }))} /></label>
                </div>
                <div className="organization-form-actions"><button className="employee-primary-button" type="submit">Upload evidence</button></div>
              </form>
              <PerformanceRows
                rows={evidenceQuery.data?.results ?? []}
                columns={["caption", "employee_name", "cycle_name", "mime_type", "created_at"]}
                loading={evidenceQuery.isLoading}
                error={evidenceQuery.error?.message}
                actions={(row) => <button className="employee-secondary-button" type="button" onClick={() => void downloadEvidence(row)}>Download</button>}
              />
            </section>
          )}
          <div className="performance-pagination">
            <span>{listQuery.data?.count ?? 0} records</span>
            <div>
              <button className="employee-secondary-button" type="button" disabled={page <= 1} onClick={() => setPage((value) => value - 1)}>Previous</button>
              <span>Page {page}</span>
              <button className="employee-secondary-button" type="button" disabled={resourceRows.length < 25} onClick={() => setPage((value) => value + 1)}>Next</button>
            </div>
          </div>
        </section>
      )}

      {tab === "reports" && canReview && (
        <section className="panel">
          <div className="panel-heading"><div><h2>Performance reports</h2><p>Download an access-controlled CSV report. Feedback identities are excluded from standard exports.</p></div></div>
          <button className="employee-primary-button" type="button" onClick={() => void downloadReport()}><Download size={15} /> Export performance report</button>
        </section>
      )}
    </section>
  );
}

function PerformanceRows({
  rows,
  columns,
  loading,
  error,
  actions,
}: {
  rows: Row[];
  columns: string[];
  loading: boolean;
  error?: string;
  actions?: (row: Row) => ReactNode;
}) {
  return (
    <div className="employee-table-card">
      {loading ? <p className="employee-state">Loading records…</p> : error ? <p className="employee-state" role="alert">{error}</p> : rows.length === 0 ? (
        <p className="employee-state">No records to display.</p>
      ) : (
        <div className="employee-table-scroll">
          <table className="employee-table">
            <thead><tr>{columns.map((column) => <th key={column}>{column.replaceAll("_", " ").toUpperCase()}</th>)}{actions && <th>ACTIONS</th>}</tr></thead>
            <tbody>{rows.map((row) => (
              <tr key={row.id}>
                {columns.map((column) => <td key={column}>{display(columnValue(row, column))}</td>)}
                {actions && <td>{actions(row)}</td>}
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </div>
  );
}
