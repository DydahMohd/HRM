import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BriefcaseBusiness,
  CalendarDays,
  Check,
  ClipboardList,
  Download,
  FileCheck2,
  Plus,
  Search,
  ShieldAlert,
  Users,
} from "lucide-react";
import { useMemo, useState, type FormEvent, type ReactNode } from "react";
import { useAuth } from "../auth/AuthContext";
import { isRecordValue } from "../../lib/apiClient";

type Tab =
  | "overview"
  | "requisitions"
  | "vacancies"
  | "applications"
  | "candidates"
  | "interviews"
  | "offers"
  | "onboarding"
  | "probation"
  | "settings";
type Row = Record<string, unknown> & { id: string };
type Page<T> = { count: number; results: T[] };

const tabs: Array<{ id: Tab; label: string; icon: typeof Users }> = [
  { id: "overview", label: "Overview", icon: BriefcaseBusiness },
  { id: "requisitions", label: "Requisitions", icon: ClipboardList },
  { id: "vacancies", label: "Vacancies", icon: BriefcaseBusiness },
  { id: "applications", label: "Applications", icon: Users },
  { id: "candidates", label: "Candidates", icon: Search },
  { id: "interviews", label: "Interviews", icon: CalendarDays },
  { id: "offers", label: "Offers", icon: FileCheck2 },
  { id: "onboarding", label: "Onboarding", icon: Check },
  { id: "probation", label: "Probation", icon: Users },
  { id: "settings", label: "Setup", icon: ClipboardList },
];

const employmentTypes = ["full_time", "part_time", "fixed_term", "temporary", "contractor", "intern"];
const applicationTransitions: Record<string, string[]> = {
  submitted: ["under_review", "withdrawn"],
  under_review: ["shortlisted", "rejected", "withdrawn"],
  shortlisted: ["interview_scheduled", "selected", "rejected", "withdrawn"],
  interview_scheduled: ["interviewed", "rejected", "withdrawn"],
  interviewed: ["selected", "rejected", "withdrawn"],
  selected: ["rejected"],
};

function row(value: unknown): value is Row {
  return isRecordValue(value) && typeof value.id === "string";
}

async function fetchPage<T>(apiRequest: ReturnType<typeof useAuth>["apiRequest"], path: string, signal?: AbortSignal): Promise<Page<T>> {
  const result = await apiRequest(path, { signal });
  if (!isRecordValue(result) || typeof result.count !== "number" || !Array.isArray(result.results)) {
    throw new Error("Recruitment service returned an invalid list response.");
  }
  return { count: result.count, results: result.results as T[] };
}

async function fetchAll<T>(apiRequest: ReturnType<typeof useAuth>["apiRequest"], path: string, signal?: AbortSignal) {
  const records: T[] = [];
  let page = 1;
  let count = 0;
  do {
    const join = path.includes("?") ? "&" : "?";
    const result = await fetchPage<T>(apiRequest, `${path}${join}page=${page}&page_size=100`, signal);
    records.push(...result.results);
    count = result.count;
    page += 1;
  } while (records.length < count);
  return records;
}

function label(value: unknown) {
  return typeof value === "string" ? value.replaceAll("_", " ") : "—";
}

function formatProfileData(value: unknown) {
  if (!Array.isArray(value) || value.length === 0) return "—";
  return value.map((entry) => typeof entry === "string" ? entry : JSON.stringify(entry)).join(" · ");
}

function dateLabel(value: unknown) {
  if (typeof value !== "string" || !value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime())
    ? value
    : new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: value.includes("T") ? "short" : undefined }).format(parsed);
}

export function RecruitmentPage() {
  const { apiRequest, apiFileRequest, session } = useAuth();
  const queryClient = useQueryClient();
  const roles = session?.user.roles ?? [];
  const canManage = roles.some((role) =>
    ["Super Administrator", "HR Administrator", "HR Officer", "Recruitment Officer"].includes(role),
  );
  const canSalary = roles.some((role) =>
    ["Super Administrator", "HR Administrator"].includes(role),
  );
  const canCreateRequisition = canManage || roles.includes("Department Manager");
  const canApprove = roles.some((role) =>
    ["Super Administrator", "HR Administrator", "HR Officer", "Department Manager", "Authorized Approver"].includes(role),
  );
  const [tab, setTab] = useState<Tab>(canManage ? "overview" : "requisitions");
  const [search, setSearch] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [requisitionDraft, setRequisitionDraft] = useState({
    title: "", department: "", position: "", vacancies: "1", employment_type: "full_time",
    required_qualifications: "", required_experience: "", responsibilities: "", justification: "",
    requested_start_date: "",
  });
  const [vacancyDraft, setVacancyDraft] = useState({
    title: "", department: "", position: "", job_description: "", responsibilities: "",
    qualifications: "", experience_requirements: "", required_skills: "", employment_type: "full_time",
    work_location: "", application_deadline: "", openings: "1",
  });
  const [interviewDraft, setInterviewDraft] = useState({
    application: "", stage: "First interview", interview_type: "video", scheduled_at: "",
    location: "", meeting_link: "",
  });
  const [offerDraft, setOfferDraft] = useState({
    application: "", position: "", department: "", proposed_salary: "", allowances: "[]",
    employment_type: "full_time", contract_duration: "", start_date: "", expires_at: "",
  });
  const [templateDraft, setTemplateDraft] = useState({ name: "", description: "" });
  const [templateTaskDraft, setTemplateTaskDraft] = useState({
    template: "", title: "", description: "", document_type: "", required: true,
  });
  const [criterionDraft, setCriterionDraft] = useState({
    kind: "screening", code: "", name: "", description: "",
    weight: "1", required: false, sequence: "1",
  });
  const [onboardingDocumentDraft, setOnboardingDocumentDraft] = useState({
    onboarding: "", document_type: "identification", name: "",
  });
  const [workflowDraft, setWorkflowDraft] = useState({
    workflow: "requisition", sequence: "1", role_code: "department_manager",
  });
  const [screening, setScreening] = useState<Row | null>(null);
  const [candidateProfile, setCandidateProfile] = useState<Row | null>(null);
  const [screenDraft, setScreenDraft] = useState({
    qualification_assessment: "", experience_assessment: "", skill_scores: "{}",
    notes: "", decision: "pass",
  });
  const [assessment, setAssessment] = useState<Row | null>(null);
  const [assessmentDraft, setAssessmentDraft] = useState({
    criterion_scores: '{"role_knowledge": 3, "communication": 3}',
    feedback: "", recommendation: "yes",
  });
  const [probationDraft, setProbationDraft] = useState({
    employee: "", start_date: "", end_date: "", duration_months: "3",
    supervisor: "", review_date: "",
  });

  const dashboardQuery = useQuery({
    queryKey: ["recruitment-dashboard"],
    enabled: canManage || roles.includes("Department Manager"),
    queryFn: () => apiRequest("/api/v1/recruitment/dashboard/"),
  });
  const resourcePaths: Partial<Record<Tab, string>> = {
    requisitions: "/api/v1/recruitment/requisitions/",
    vacancies: "/api/v1/recruitment/vacancies/",
    applications: "/api/v1/recruitment/applications/",
    candidates: "/api/v1/recruitment/candidates/",
    interviews: "/api/v1/recruitment/interviews/",
    offers: "/api/v1/recruitment/offers/",
    onboarding: "/api/v1/recruitment/onboarding/",
    probation: "/api/v1/recruitment/probation/",
  };
  const resourceQuery = useQuery({
    queryKey: ["recruitment-resource", tab],
    enabled: tab !== "overview" && tab !== "settings",
    queryFn: () => fetchAll<Row>(apiRequest, resourcePaths[tab] ?? ""),
  });
  const departmentQuery = useQuery({
    queryKey: ["recruitment-departments"],
    enabled: canCreateRequisition || canManage,
    queryFn: () => fetchAll<Row>(apiRequest, "/api/v1/departments/?status=active"),
  });
  const positionQuery = useQuery({
    queryKey: ["recruitment-positions"],
    enabled: canCreateRequisition || canManage,
    queryFn: () => fetchAll<Row>(apiRequest, "/api/v1/positions/?status=active"),
  });
  const employeeQuery = useQuery({
    queryKey: ["recruitment-employees"],
    enabled: tab === "probation",
    queryFn: () => fetchAll<Row>(apiRequest, "/api/v1/employees/?employment_status=active"),
  });
  const templatesQuery = useQuery({
    queryKey: ["recruitment-onboarding-templates"],
    enabled: tab === "settings" || tab === "offers",
    queryFn: () => fetchAll<Row>(apiRequest, "/api/v1/recruitment/onboarding/templates/"),
  });
  const templateTasksQuery = useQuery({
    queryKey: ["recruitment-onboarding-template-tasks"],
    enabled: tab === "settings",
    queryFn: () => fetchAll<Row>(apiRequest, "/api/v1/recruitment/onboarding/template-tasks/"),
  });
  const selectableApplicationsQuery = useQuery({
    queryKey: ["recruitment-selectable-applications"],
    enabled: tab === "offers" || tab === "interviews",
    queryFn: () => fetchAll<Row>(apiRequest, "/api/v1/recruitment/applications/"),
  });
  const workflowQuery = useQuery({
    queryKey: ["recruitment-workflows"],
    enabled: tab === "settings",
    queryFn: () => fetchAll<Row>(apiRequest, "/api/v1/recruitment/workflow-steps/"),
  });
  const criteriaQuery = useQuery({
    queryKey: ["recruitment-criteria"],
    enabled: tab === "settings",
    queryFn: () => fetchAll<Row>(apiRequest, "/api/v1/recruitment/criteria/"),
  });
  const applicationRows = (resourceQuery.data ?? []).filter((item) =>
    tab !== "applications" || !search || `${item.candidate_name ?? ""} ${item.vacancy_title ?? ""} ${item.status ?? ""}`.toLowerCase().includes(search.toLowerCase()),
  );
  const vacancyRows = (resourceQuery.data ?? []).filter((item) =>
    tab !== "vacancies" || !search || `${item.title ?? ""} ${item.department_name ?? ""} ${item.status ?? ""}`.toLowerCase().includes(search.toLowerCase()),
  );
  const requisitionRows = (resourceQuery.data ?? []).filter((item) =>
    tab !== "requisitions" || !search || `${item.title ?? ""} ${item.department_name ?? ""} ${item.status ?? ""}`.toLowerCase().includes(search.toLowerCase()),
  );
  const applications = useMemo(() => applicationRows.filter(row), [applicationRows]);
  const applicationsForForms = (selectableApplicationsQuery.data ?? []).filter(row);
  const departments = departmentQuery.data ?? [];
  const positions = positionQuery.data ?? [];
  const vacancies = vacancyRows.filter(row);
  const requisitions = requisitionRows.filter(row);
  const resourceRows = (resourceQuery.data ?? []).filter((item) =>
    !search || JSON.stringify(item).toLowerCase().includes(search.toLowerCase()),
  );
  const dashboard = isRecordValue(dashboardQuery.data) ? dashboardQuery.data : {};
  const stages = Array.isArray(dashboard.pipeline) ? dashboard.pipeline.filter(isRecordValue) : [];
  const trends = Array.isArray(dashboard.recruitment_trends) ? dashboard.recruitment_trends.filter(isRecordValue) : [];
  const maxTrend = Math.max(1, ...trends.map((item) => typeof item.applications === "number" ? item.applications : 0));

  async function mutate(path: string, method: "POST" | "PATCH" | "PUT", data: unknown, success: string) {
    setError("");
    setNotice("");
    try {
      await apiRequest(path, {
        method,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data ?? {}),
      });
      setNotice(success);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["recruitment-resource"] }),
        queryClient.invalidateQueries({ queryKey: ["recruitment-dashboard"] }),
        queryClient.invalidateQueries({ queryKey: ["recruitment-onboarding-templates"] }),
        queryClient.invalidateQueries({ queryKey: ["recruitment-workflows"] }),
        queryClient.invalidateQueries({ queryKey: ["recruitment-onboarding-template-tasks"] }),
        queryClient.invalidateQueries({ queryKey: ["recruitment-criteria"] }),
      ]);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "The recruitment action failed.");
    }
  }

  async function submitForm(event: FormEvent<HTMLFormElement>, path: string, data: unknown, success: string) {
    event.preventDefault();
    await mutate(path, "POST", data, success);
  }

  async function downloadReport() {
    setError("");
    try {
      const file = await apiFileRequest("/api/v1/recruitment/reports/");
      const url = URL.createObjectURL(file);
      const link = document.createElement("a");
      link.href = url;
      link.download = "recruitment-report.csv";
      link.click();
      URL.revokeObjectURL(url);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Could not download the report.");
    }
  }

  async function downloadResume(applicationId: string) {
    setError("");
    try {
      const file = await apiFileRequest(`/api/v1/recruitment/applications/${applicationId}/resume/`);
      const url = URL.createObjectURL(file);
      const link = document.createElement("a");
      link.href = url;
      link.download = `candidate-cv-${applicationId}.pdf`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "The CV could not be downloaded.");
    }
  }

  async function downloadOnboardingDocument(documentId: string, name: string) {
    setError("");
    try {
      const file = await apiFileRequest(`/api/v1/recruitment/onboarding/documents/${documentId}/download/`);
      const url = URL.createObjectURL(file);
      const link = document.createElement("a");
      link.href = url;
      link.download = name || "onboarding-document";
      link.click();
      URL.revokeObjectURL(url);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "The onboarding document could not be downloaded.");
    }
  }

  async function issueOffer(offerId: string) {
    setError("");
    try {
      const result = await apiRequest(`/api/v1/recruitment/offers/${offerId}/issue/`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      if (!isRecordValue(result) || typeof result.acceptance_token !== "string") {
        throw new Error("Offer was issued, but the service did not return a candidate link.");
      }
      setNotice(`Offer issued. Share this secure link with the candidate: ${window.location.origin}/offer/${result.acceptance_token}`);
      await queryClient.invalidateQueries({ queryKey: ["recruitment-resource"] });
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "The offer could not be issued.");
    }
  }

  async function uploadOnboardingDocument(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setNotice("");
    const form = event.currentTarget;
    const formData = new FormData(form);
    try {
      await apiRequest("/api/v1/recruitment/onboarding/documents/", {
        method: "POST",
        body: formData,
      });
      setNotice("Onboarding document uploaded securely.");
      await queryClient.invalidateQueries({ queryKey: ["recruitment-resource"] });
      form.reset();
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "The onboarding document could not be uploaded.");
    }
  }

  async function createCriterion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await mutate("/api/v1/recruitment/criteria/", "POST", {
      ...criterionDraft,
      weight: Number(criterionDraft.weight),
      sequence: Number(criterionDraft.sequence),
      code: criterionDraft.code.toLowerCase().replace(/[^a-z0-9-]+/g, "-").replace(/^-|-$/g, ""),
    }, "Evaluation criterion saved.");
  }

  async function createOffer(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    let allowances: unknown;
    try {
      allowances = JSON.parse(offerDraft.allowances);
      if (!Array.isArray(allowances)) throw new Error();
    } catch {
      setError("Allowances must be a JSON array.");
      return;
    }
    await mutate("/api/v1/recruitment/offers/", "POST", {
      ...offerDraft,
      proposed_salary: offerDraft.proposed_salary,
      allowances,
    }, "Offer created.");
  }

  async function createScreening(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!screening) return;
    let scores: unknown;
    try {
      scores = JSON.parse(screenDraft.skill_scores);
    } catch {
      setError("Skill scores must be valid JSON.");
      return;
    }
    await mutate("/api/v1/recruitment/screenings/", "POST", {
      ...screenDraft, application: screening.id, skill_scores: scores,
    }, "Screening assessment saved.");
    setScreening(null);
  }

  async function createAssessment(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!assessment) return;
    let scores: unknown;
    try {
      scores = JSON.parse(assessmentDraft.criterion_scores);
    } catch {
      setError("Scorecard criteria must be valid JSON.");
      return;
    }
    await mutate("/api/v1/recruitment/interview-assessments/", "POST", {
      ...assessmentDraft, interview: assessment.id, criterion_scores: scores,
    }, "Interview scorecard saved.");
    setAssessment(null);
  }

  return (
    <section className="dashboard recruitment-page">
      <div className="page-heading">
        <div>
          <div className="eyebrow">PEOPLE OPERATIONS</div>
          <h1>Recruitment & onboarding</h1>
          <p className="page-subtitle">Manage the hiring journey from workforce request to new-hire readiness.</p>
        </div>
        <div className="recruitment-heading-actions">
          <a className="employee-secondary-button" href={`/careers/${session?.organization.slug ?? ""}`} target="_blank" rel="noreferrer">Careers portal</a>
          {canManage && <button className="employee-secondary-button" type="button" onClick={() => void downloadReport()}><Download size={14} /> Export report</button>}
        </div>
      </div>
      {!canManage && !roles.includes("Department Manager") && (
        <div className="employee-state"><ShieldAlert size={18} /> Your role does not have permission to access recruitment records.</div>
      )}
      {notice && <div className="auth-success" role="status">{notice}</div>}
      {error && <div className="auth-error" role="alert">{error}</div>}
      <nav className="attendance-tabs recruitment-tabs" aria-label="Recruitment sections">
        {tabs.map((item) => {
          const Icon = item.icon;
          if (!canManage && !canCreateRequisition && !["overview", "requisitions"].includes(item.id)) return null;
          if (!canManage && ["candidates", "offers", "settings", "probation"].includes(item.id)) return null;
          return (
            <button type="button" key={item.id} className={`attendance-tab ${tab === item.id ? "is-active" : ""}`} onClick={() => { setTab(item.id); setSearch(""); }}>
              <Icon size={14} /> {item.label}
            </button>
          );
        })}
      </nav>

      {tab === "overview" && (
        <>
          {dashboardQuery.isPending ? <div className="employee-state">Loading recruitment metrics…</div> : dashboardQuery.isError ? <div className="employee-state">Recruitment dashboard could not be loaded.</div> : (
            <>
              <section className="metric-grid" aria-label="Recruitment metrics">
                <Metric title="Open vacancies" value={dashboard.open_vacancies} icon={<BriefcaseBusiness size={16} />} tone="blue" />
                <Metric title="Applications" value={dashboard.total_applications} icon={<Users size={16} />} tone="green" />
                <Metric title="Under review" value={dashboard.candidates_under_review} icon={<Search size={16} />} tone="amber" />
                <Metric title="Shortlisted" value={dashboard.shortlisted_candidates} icon={<Check size={16} />} tone="violet" />
                <Metric title="Pending offers" value={dashboard.pending_offers} icon={<FileCheck2 size={16} />} tone="amber" />
                <Metric title="Accepted offers" value={dashboard.accepted_offers} icon={<Check size={16} />} tone="green" />
                <Metric title="Onboarding tasks" value={dashboard.pending_onboarding_tasks} icon={<ClipboardList size={16} />} tone="blue" />
                <Metric title="Completed onboardings" value={dashboard.completed_onboardings} icon={<Users size={16} />} tone="violet" />
                <Metric title="Incomplete documents" value={dashboard.incomplete_documents} icon={<FileCheck2 size={16} />} tone="amber" />
                <Metric title="On probation" value={dashboard.employees_on_probation} icon={<Users size={16} />} tone="green" />
              </section>
              <div className="content-grid recruitment-dashboard-grid">
                <article className="panel">
                  <div className="panel-heading"><div><h2>Hiring pipeline</h2><p>Current application stages from live applications</p></div></div>
                  <div className="recruitment-pipeline">
                    {stages.map((stage) => {
                      const count = typeof stage.count === "number" ? stage.count : 0;
                      const max = Math.max(1, ...stages.map((entry) => typeof entry.count === "number" ? entry.count : 0));
                      return <div className="pipeline-row" key={String(stage.status)}>
                        <span>{label(stage.label)}</span><div className="pipeline-track"><i style={{ width: `${Math.max(count ? 5 : 0, count / max * 100)}%` }} /></div><strong>{count}</strong>
                      </div>;
                    })}
                    {!stages.length && <div className="employee-state compact">No applications have entered the pipeline.</div>}
                  </div>
                  <div className="recruitment-summary-line">
                    <span>Average time to hire</span><strong>{typeof dashboard.average_time_to_hire_days === "number" ? `${dashboard.average_time_to_hire_days} days` : "—"}</strong>
                    <span>Hiring conversion</span><strong>{typeof dashboard.recruitment_conversion_rate === "number" ? `${dashboard.recruitment_conversion_rate}%` : "0%"}</strong>
                  </div>
                </article>
                <article className="panel">
                  <div className="panel-heading"><div><h2>Applications by department</h2><p>Current submitted application volume</p></div></div>
                  <div className="recruitment-departments">
                    {Array.isArray(dashboard.applications_by_department) && dashboard.applications_by_department.filter(isRecordValue).map((item) => (
                      <div className="recruitment-department-row" key={String(item.department)}><span>{String(item.department ?? "Unassigned")}</span><strong>{String(item.count ?? 0)}</strong></div>
                    ))}
                    {(!Array.isArray(dashboard.applications_by_department) || dashboard.applications_by_department.length === 0) && <div className="employee-state compact">Department trend data will appear when applications arrive.</div>}
                  </div>
                </article>
              </div>
              <article className="panel recruitment-trend-panel">
                <div className="panel-heading"><div><h2>Recruitment trends</h2><p>Applications received over the last six months</p></div></div>
                <div className="recruitment-trend-chart">{trends.map((item) => {
                  const amount = typeof item.applications === "number" ? item.applications : 0;
                  return <div className="recruitment-trend-column" key={String(item.month)}><strong>{amount}</strong><i style={{ height: `${Math.max(amount ? 6 : 1, amount / maxTrend * 100)}%` }} /><span>{String(item.month).slice(5)}</span></div>;
                })}{!trends.length && <div className="employee-state compact">Application trend data will appear when candidates apply.</div>}</div>
              </article>
              <article className="panel hires-panel">
                <div className="panel-heading hires-heading"><div><h2>Upcoming interviews</h2><p>Scheduled panel conversations</p></div><span className="table-count">{Array.isArray(dashboard.upcoming_interviews) ? dashboard.upcoming_interviews.length : 0} scheduled</span></div>
                <div className="table-scroll"><table><thead><tr><th>CANDIDATE</th><th>VACANCY</th><th>STAGE</th><th>DATE</th></tr></thead><tbody>
                  {Array.isArray(dashboard.upcoming_interviews) && dashboard.upcoming_interviews.filter(isRecordValue).map((interview) => <tr key={String(interview.id)}><td><strong>{String(interview.candidate ?? "—")}</strong></td><td>{String(interview.vacancy ?? "—")}</td><td>{String(interview.stage ?? "—")}</td><td>{dateLabel(interview.scheduled_at)}</td></tr>)}
                </tbody></table>{(!Array.isArray(dashboard.upcoming_interviews) || dashboard.upcoming_interviews.length === 0) && <div className="employee-state compact">No upcoming interviews.</div>}</div>
              </article>
            </>
          )}
        </>
      )}

      {tab === "requisitions" && (
        <div className="content-grid recruitment-content-grid">
          {canCreateRequisition && <article className="panel">
            <div className="panel-heading"><div><h2>New job requisition</h2><p>Send a department workforce request through approval.</p></div></div>
            <form className="organization-form" onSubmit={(event) => void submitForm(event, "/api/v1/recruitment/requisitions/", {
              ...requisitionDraft, vacancies: Number(requisitionDraft.vacancies),
            }, "Requisition submitted as a draft.")}>
              <div className="organization-fields">
                <Field label="Requisition title" value={requisitionDraft.title} onChange={(title) => setRequisitionDraft({ ...requisitionDraft, title })} required />
                <SelectField label="Department" value={requisitionDraft.department} onChange={(department) => setRequisitionDraft({ ...requisitionDraft, department, position: "" })} options={departments.map((item) => [item.id, String(item.name)])} required />
                <SelectField label="Position" value={requisitionDraft.position} onChange={(position) => setRequisitionDraft({ ...requisitionDraft, position })} options={positions.filter((item) => !requisitionDraft.department || item.department === requisitionDraft.department).map((item) => [item.id, String(item.title)])} required />
                <Field label="Vacancies" type="number" min="1" value={requisitionDraft.vacancies} onChange={(vacancies) => setRequisitionDraft({ ...requisitionDraft, vacancies })} required />
                <SelectField label="Employment type" value={requisitionDraft.employment_type} onChange={(employment_type) => setRequisitionDraft({ ...requisitionDraft, employment_type })} options={employmentTypes.map((value) => [value, label(value)])} />
                <Field label="Requested start date" type="date" value={requisitionDraft.requested_start_date} onChange={(requested_start_date) => setRequisitionDraft({ ...requisitionDraft, requested_start_date })} />
                <Field label="Required experience" value={requisitionDraft.required_experience} onChange={(required_experience) => setRequisitionDraft({ ...requisitionDraft, required_experience })} />
                <Field label="Required qualifications" value={requisitionDraft.required_qualifications} onChange={(required_qualifications) => setRequisitionDraft({ ...requisitionDraft, required_qualifications })} wide />
                <TextField label="Responsibilities" value={requisitionDraft.responsibilities} onChange={(responsibilities) => setRequisitionDraft({ ...requisitionDraft, responsibilities })} />
                <TextField label="Justification" value={requisitionDraft.justification} onChange={(justification) => setRequisitionDraft({ ...requisitionDraft, justification })} required />
              </div>
              <div className="organization-form-actions"><button className="employee-primary-button" type="submit"><Plus size={14} /> Save requisition</button></div>
            </form>
          </article>}
          <article className="panel">
            <Toolbar search={search} setSearch={setSearch} count={requisitions.length} title="Requisition register" />
            {resourceQuery.isPending ? <div className="employee-state">Loading requisitions…</div> : <div className="table-scroll"><table><thead><tr><th>REQUEST</th><th>DEPARTMENT</th><th>VACANCIES</th><th>STATUS</th><th>APPROVALS</th><th>ACTIONS</th></tr></thead><tbody>
              {requisitions.map((item) => <tr key={item.id}><td><strong>{String(item.title)}</strong><small>{String(item.position_title ?? "")}</small></td><td>{String(item.department_name ?? "—")}</td><td>{String(item.vacancies)}</td><td><Status value={item.status} /></td><td>{Array.isArray(item.approvals) ? item.approvals.map((approval) => isRecordValue(approval) ? `${label(approval.role_code)}: ${label(approval.status)}` : "").join(" · ") : "Workflow"}</td><td><div className="recruitment-actions">{item.status === "draft" && <button type="button" className="employee-secondary-button" onClick={() => void mutate(`/api/v1/recruitment/requisitions/${item.id}/submit/`, "POST", {}, "Requisition submitted for approval.")}>Submit</button>}{item.status === "awaiting_approval" && canApprove && <><button type="button" className="employee-secondary-button" onClick={() => void mutate(`/api/v1/recruitment/requisitions/${item.id}/approve/`, "POST", { comments: "Reviewed in recruitment workspace" }, "Approval recorded.")}>Approve</button><button type="button" className="employee-secondary-button" onClick={() => void mutate(`/api/v1/recruitment/requisitions/${item.id}/reject/`, "POST", { comments: "Please review the request" }, "Requisition rejected.")}>Reject</button></>}</div></td></tr>)}
            </tbody></table>{!requisitions.length && <div className="employee-state compact">No requisitions match your access scope.</div>}</div>}
          </article>
        </div>
      )}

      {tab === "vacancies" && (
        <>
          {canManage && <article className="panel recruitment-form-panel">
            <div className="panel-heading"><div><h2>Create a vacancy</h2><p>Vacancies remain private until an authorized user publishes them.</p></div></div>
            <form className="organization-form" onSubmit={(event) => void submitForm(event, "/api/v1/recruitment/vacancies/", {
              ...vacancyDraft,
              openings: Number(vacancyDraft.openings),
              required_skills: vacancyDraft.required_skills.split(",").map((skill) => skill.trim()).filter(Boolean),
            }, "Vacancy saved as a draft.")}>
              <div className="organization-fields">
                <Field label="Job title" value={vacancyDraft.title} onChange={(title) => setVacancyDraft({ ...vacancyDraft, title })} required />
                <SelectField label="Department" value={vacancyDraft.department} onChange={(department) => setVacancyDraft({ ...vacancyDraft, department, position: "" })} options={departments.map((item) => [item.id, String(item.name)])} required />
                <SelectField label="Position" value={vacancyDraft.position} onChange={(position) => setVacancyDraft({ ...vacancyDraft, position })} options={positions.filter((item) => !vacancyDraft.department || item.department === vacancyDraft.department).map((item) => [item.id, String(item.title)])} required />
                <SelectField label="Employment type" value={vacancyDraft.employment_type} onChange={(employment_type) => setVacancyDraft({ ...vacancyDraft, employment_type })} options={employmentTypes.map((value) => [value, label(value)])} />
                <Field label="Application deadline" type="date" value={vacancyDraft.application_deadline} onChange={(application_deadline) => setVacancyDraft({ ...vacancyDraft, application_deadline })} />
                <Field label="Open positions" type="number" min="1" value={vacancyDraft.openings} onChange={(openings) => setVacancyDraft({ ...vacancyDraft, openings })} required />
                <Field label="Work location" value={vacancyDraft.work_location} onChange={(work_location) => setVacancyDraft({ ...vacancyDraft, work_location })} />
                <Field label="Required skills (comma separated)" value={vacancyDraft.required_skills} onChange={(required_skills) => setVacancyDraft({ ...vacancyDraft, required_skills })} />
                <TextField label="Job description" value={vacancyDraft.job_description} onChange={(job_description) => setVacancyDraft({ ...vacancyDraft, job_description })} required />
                <TextField label="Responsibilities" value={vacancyDraft.responsibilities} onChange={(responsibilities) => setVacancyDraft({ ...vacancyDraft, responsibilities })} />
                <TextField label="Qualifications" value={vacancyDraft.qualifications} onChange={(qualifications) => setVacancyDraft({ ...vacancyDraft, qualifications })} />
                <Field label="Experience requirements" value={vacancyDraft.experience_requirements} onChange={(experience_requirements) => setVacancyDraft({ ...vacancyDraft, experience_requirements })} />
              </div>
              <div className="organization-form-actions"><button className="employee-primary-button" type="submit"><Plus size={14} /> Save vacancy</button></div>
            </form>
          </article>}
          <article className="panel hires-panel"><Toolbar search={search} setSearch={setSearch} count={vacancies.length} title="Vacancy directory" />
            {resourceQuery.isPending ? <div className="employee-state">Loading vacancies…</div> : <div className="table-scroll"><table><thead><tr><th>ROLE</th><th>DEPARTMENT</th><th>DEADLINE</th><th>APPLICATIONS</th><th>STATUS</th><th>ACTIONS</th></tr></thead><tbody>
              {vacancies.map((item) => <tr key={item.id}><td><strong>{String(item.title)}</strong><small>{String(item.position_title ?? "")}</small></td><td>{String(item.department_name ?? "—")}</td><td>{dateLabel(item.application_deadline)}</td><td>{String(item.application_count ?? 0)}</td><td><Status value={item.status} /></td><td><div className="recruitment-actions">{canManage && item.status === "draft" && <button className="employee-secondary-button" type="button" onClick={() => void mutate(`/api/v1/recruitment/vacancies/${item.id}/publish/`, "POST", {}, "Vacancy published to careers portal.")}>Publish</button>}{canManage && item.status === "published" && <button className="employee-secondary-button" type="button" onClick={() => void mutate(`/api/v1/recruitment/vacancies/${item.id}/close/`, "POST", {}, "Vacancy closed.")}>Close</button>}{canManage && item.status !== "archived" && <button className="employee-secondary-button" type="button" onClick={() => void mutate(`/api/v1/recruitment/vacancies/${item.id}/archive/`, "POST", {}, "Vacancy archived.")}>Archive</button>}</div></td></tr>)}
            </tbody></table>{!vacancies.length && <div className="employee-state compact">No vacancies found.</div>}</div>}
          </article>
        </>
      )}

      {tab === "applications" && (
        <article className="panel">
          <Toolbar search={search} setSearch={setSearch} count={applications.length} title="Application pipeline" />
          {resourceQuery.isPending ? <div className="employee-state">Loading applications…</div> : <div className="table-scroll"><table><thead><tr><th>CANDIDATE</th><th>VACANCY</th><th>APPLIED</th><th>STATUS</th><th>DOCUMENTS</th><th>REVIEW ACTIONS</th></tr></thead><tbody>
            {applications.map((item) => <tr key={item.id}><td><strong>{String(item.candidate_name ?? "Candidate")}</strong><small>{String(item.candidate_email ?? "")}</small></td><td>{String(item.vacancy_title ?? "—")}<small>{String(item.department_name ?? "")}</small></td><td>{dateLabel(item.applied_at)}</td><td><Status value={item.status} /></td><td><button className="recruitment-inline-link" type="button" onClick={() => void downloadResume(item.id)}>Download CV</button></td><td><div className="recruitment-actions"><button className="employee-secondary-button" type="button" onClick={() => { setScreening(item); setScreenDraft({ ...screenDraft, decision: "pass" }); }}>Screen</button>{(applicationTransitions[String(item.status)] ?? []).map((next) => <button key={next} className="employee-secondary-button" type="button" onClick={() => void mutate(`/api/v1/recruitment/applications/${item.id}/transition/`, "POST", { status: next }, `Application moved to ${label(next)}.`)}>{label(next)}</button>)}</div></td></tr>)}
          </tbody></table>{!applications.length && <div className="employee-state compact">No applications yet. Published job ads will appear in the careers portal.</div>}</div>}
        </article>
      )}

      {tab === "candidates" && <article className="panel"><Toolbar search={search} setSearch={setSearch} count={resourceRows.length} title="Candidate directory" />
        {resourceQuery.isPending ? <div className="employee-state">Loading candidate profiles…</div> : <div className="table-scroll"><table><thead><tr><th>NAME</th><th>EMAIL</th><th>PHONE</th><th>NATIONALITY</th><th>APPLICATIONS</th><th>STATUS</th><th>PROFILE</th></tr></thead><tbody>
        {resourceRows.filter(row).map((item) => <tr key={item.id}><td><strong>{String(item.full_name)}</strong></td><td>{String(item.email)}</td><td>{String(item.phone ?? "—")}</td><td>{String(item.nationality ?? "—")}</td><td>{String(item.application_count ?? 0)}</td><td>{item.employee_id ? <Status value="hired" /> : <Status value="candidate" />}</td><td><div className="recruitment-actions"><button type="button" className="employee-secondary-button" onClick={() => setCandidateProfile(item)}>View profile</button>{!item.employee_id && <button type="button" className="employee-secondary-button" onClick={() => { if (window.confirm("Anonymize this candidate and remove their recruitment documents? This cannot be undone.")) void mutate(`/api/v1/recruitment/candidates/${item.id}/anonymize/`, "POST", {}, "Candidate personal data anonymized."); }}>Anonymize</button>}</div></td></tr>)}
        </tbody></table>{!resourceRows.length && <div className="employee-state compact">No candidate profiles found.</div>}</div>}</article>}

      {tab === "interviews" && <div className="recruitment-vertical">
        {canManage && <article className="panel"><div className="panel-heading"><div><h2>Schedule an interview</h2><p>Assign a stage, date, location and panel members.</p></div></div>
          <form className="organization-form" onSubmit={(event) => void submitForm(event, "/api/v1/recruitment/interviews/", {
            ...interviewDraft, panel_member_ids: [],
          }, "Interview scheduled.")}>
            <div className="organization-fields">
              <SelectField label="Candidate application" value={interviewDraft.application} onChange={(application) => setInterviewDraft({ ...interviewDraft, application })} options={applicationsForForms.map((item) => [item.id, `${String(item.candidate_name)} — ${String(item.vacancy_title)}`])} required />
              <Field label="Interview stage" value={interviewDraft.stage} onChange={(stage) => setInterviewDraft({ ...interviewDraft, stage })} required />
              <SelectField label="Interview type" value={interviewDraft.interview_type} onChange={(interview_type) => setInterviewDraft({ ...interviewDraft, interview_type })} options={["phone", "video", "in_person", "technical", "panel"].map((value) => [value, label(value)])} />
              <Field label="Date and time" type="datetime-local" value={interviewDraft.scheduled_at} onChange={(scheduled_at) => setInterviewDraft({ ...interviewDraft, scheduled_at })} required />
              <Field label="Location" value={interviewDraft.location} onChange={(location) => setInterviewDraft({ ...interviewDraft, location })} />
              <Field label="Meeting link" type="url" value={interviewDraft.meeting_link} onChange={(meeting_link) => setInterviewDraft({ ...interviewDraft, meeting_link })} />
            </div>
            <div className="organization-form-actions"><button className="employee-primary-button" type="submit"><CalendarDays size={14} /> Schedule</button></div>
          </form>
        </article>}
        <article className="panel"><Toolbar search={search} setSearch={setSearch} count={resourceRows.length} title="Interview calendar" />
          <RowsTable rows={resourceRows} columns={["candidate_name", "vacancy_title", "stage", "interview_type", "scheduled_at", "status"]} labels={["CANDIDATE", "VACANCY", "STAGE", "TYPE", "SCHEDULED", "STATUS"]} render={(item, key) => key === "scheduled_at" ? dateLabel(item[key]) : key === "status" ? <Status value={item[key]} /> : String(item[key] ?? "—")} actions={(item) => <div className="recruitment-actions"><button type="button" className="employee-secondary-button" onClick={() => { setAssessment(item); setAssessmentDraft({ criterion_scores: '{"role_knowledge": 3, "communication": 3}', feedback: "", recommendation: "yes" }); }}>Scorecard</button><button type="button" className="employee-secondary-button" onClick={() => void mutate(`/api/v1/recruitment/interviews/${item.id}/complete/`, "POST", {}, "Interview marked complete.")}>Complete</button></div>} />
        </article>
      </div>}

      {tab === "offers" && <div className="recruitment-vertical">
        {canSalary && <article className="panel"><div className="panel-heading"><div><h2>Prepare a job offer</h2><p>Salary terms are permission-protected and require approval before issue.</p></div></div>
          <form className="organization-form" onSubmit={(event) => void createOffer(event)}>
            <div className="organization-fields">
              <SelectField label="Selected candidate" value={offerDraft.application} onChange={(application) => setOfferDraft({ ...offerDraft, application })} options={applicationsForForms.filter((item) => ["selected", "offer_rejected"].includes(String(item.status))).map((item) => [item.id, `${String(item.candidate_name)} — ${String(item.vacancy_title)}`])} required />
              <SelectField label="Position" value={offerDraft.position} onChange={(position) => setOfferDraft({ ...offerDraft, position })} options={positions.map((item) => [item.id, String(item.title)])} required />
              <SelectField label="Department" value={offerDraft.department} onChange={(department) => setOfferDraft({ ...offerDraft, department })} options={departments.map((item) => [item.id, String(item.name)])} required />
              <Field label="Proposed salary" type="number" min="0" step="0.01" value={offerDraft.proposed_salary} onChange={(proposed_salary) => setOfferDraft({ ...offerDraft, proposed_salary })} required />
              <Field label="Contract duration" value={offerDraft.contract_duration} onChange={(contract_duration) => setOfferDraft({ ...offerDraft, contract_duration })} placeholder="e.g. 12 months" />
              <SelectField label="Employment type" value={offerDraft.employment_type} onChange={(employment_type) => setOfferDraft({ ...offerDraft, employment_type })} options={employmentTypes.map((value) => [value, label(value)])} />
              <Field label="Start date" type="date" value={offerDraft.start_date} onChange={(start_date) => setOfferDraft({ ...offerDraft, start_date })} required />
              <Field label="Offer expiry" type="date" value={offerDraft.expires_at} onChange={(expires_at) => setOfferDraft({ ...offerDraft, expires_at })} required />
              <TextField label="Allowances (JSON array)" value={offerDraft.allowances} onChange={(allowances) => setOfferDraft({ ...offerDraft, allowances })} />
            </div>
            <div className="organization-form-actions"><button className="employee-primary-button" type="submit"><Plus size={14} /> Save offer</button></div>
          </form>
        </article>}
        <article className="panel"><Toolbar search={search} setSearch={setSearch} count={resourceRows.length} title="Offer register" />
          <div className="table-scroll"><table><thead><tr><th>CANDIDATE</th><th>POSITION</th><th>START DATE</th><th>STATUS</th><th>OFFER TERMS</th><th>ACTIONS</th></tr></thead><tbody>
            {resourceRows.filter(row).map((item) => <tr key={item.id}><td><strong>{String(item.candidate_name)}</strong><small>{String(item.candidate_email)}</small></td><td>{String(item.position_title ?? "—")}</td><td>{dateLabel(item.start_date)}</td><td><Status value={item.status} /></td><td>{canSalary ? `${String(item.proposed_salary ?? "—")} ${String(item.department_name ?? "")}` : "Restricted"}</td><td><div className="recruitment-actions">{item.status === "draft" && <button className="employee-secondary-button" type="button" onClick={() => void mutate(`/api/v1/recruitment/offers/${item.id}/submit/`, "POST", {}, "Offer submitted for approval.")}>Submit</button>}{item.status === "awaiting_approval" && <button className="employee-secondary-button" type="button" onClick={() => void mutate(`/api/v1/recruitment/offers/${item.id}/approve/`, "POST", { comments: "Approved in recruitment workspace" }, "Offer approval recorded.")}>Approve</button>}{item.status === "approved" && canSalary && <button className="employee-secondary-button" type="button" onClick={() => void issueOffer(item.id)}>Issue / get candidate link</button>}{item.status === "accepted" && !item.employee_number && <button className="employee-secondary-button" type="button" onClick={() => void mutate(`/api/v1/recruitment/offers/${item.id}/convert/`, "POST", {}, "Candidate converted to employee.")}>Convert to employee</button>}</div></td></tr>)}
          </tbody></table>{!resourceRows.length && <div className="employee-state compact">No offers have been prepared.</div>}</div>
        </article>
      </div>}

      {tab === "onboarding" && <article className="panel"><Toolbar search={search} setSearch={setSearch} count={resourceRows.length} title="Onboarding dashboard" />
        {canManage && resourceRows.length > 0 && <form className="organization-form recruitment-document-upload" onSubmit={(event) => void uploadOnboardingDocument(event)}>
          <div className="organization-fields">
            <label className="organization-field">New hire onboarding<select name="onboarding" value={onboardingDocumentDraft.onboarding} onChange={(event) => setOnboardingDocumentDraft({ ...onboardingDocumentDraft, onboarding: event.target.value })} required><option value="">Select…</option>{resourceRows.filter(row).map((item) => <option value={item.id} key={item.id}>{String(item.candidate_name)} — {String(item.vacancy_title)}</option>)}</select></label>
            <label className="organization-field">Document category<select name="document_type" value={onboardingDocumentDraft.document_type} onChange={(event) => setOnboardingDocumentDraft({ ...onboardingDocumentDraft, document_type: event.target.value })}><option value="identification">Identity document</option><option value="academic">Academic certificate</option><option value="professional">Professional certificate</option><option value="contract">Employment contract</option><option value="bank">Bank details</option><option value="other">Other</option></select></label>
            <label className="organization-field">Document name<input name="name" value={onboardingDocumentDraft.name} onChange={(event) => setOnboardingDocumentDraft({ ...onboardingDocumentDraft, name: event.target.value })} required /></label>
            <label className="organization-field">PDF or supported image<input name="file" type="file" accept=".pdf,.jpg,.jpeg,.png,.webp" required /></label>
          </div>
          <div className="organization-form-actions"><button className="employee-primary-button" type="submit"><Plus size={14} /> Upload private document</button></div>
        </form>}
        <RowsTable rows={resourceRows} columns={["candidate_name", "vacancy_title", "status", "started_at", "employee_number"]} labels={["NEW HIRE", "POSITION", "STATUS", "STARTED", "EMPLOYEE NO."]} render={(item, key) => key === "status" ? <Status value={item[key]} /> : dateLabel(item[key])} actions={(item) => <div className="recruitment-task-list">{Array.isArray(item.tasks) && item.tasks.filter(isRecordValue).map((task) => <button key={String(task.id)} className={`recruitment-task ${task.completed_at ? "is-complete" : ""}`} disabled={!canManage || Boolean(task.completed_at)} onClick={() => void mutate(`/api/v1/recruitment/onboarding/tasks/${String(task.id)}/`, "PATCH", { complete: true, notes: "Completed by authorized HR user" }, "Onboarding task completed.")}>{task.completed_at ? "✓ " : "○ "}{String(task.title)}{task.document_type ? ` · ${label(task.document_type)}` : ""}</button>)}{Array.isArray(item.documents) && item.documents.filter(isRecordValue).map((document) => <button key={String(document.id)} type="button" className="recruitment-inline-link" onClick={() => void downloadOnboardingDocument(String(document.id), String(document.file_name ?? document.name ?? "document"))}>Download {String(document.name ?? "document")}</button>)}</div>} />
      </article>}

      {tab === "probation" && <div className="recruitment-vertical">
        {canManage && <article className="panel"><div className="panel-heading"><div><h2>Schedule probation review</h2><p>Configure review dates and record authorized decisions.</p></div></div>
          <form className="organization-form" onSubmit={(event) => void submitForm(event, "/api/v1/recruitment/probation/", {
            ...probationDraft, duration_months: Number(probationDraft.duration_months),
            supervisor: probationDraft.supervisor || null,
          }, "Probation review created.")}>
            <div className="organization-fields">
              <SelectField label="Employee" value={probationDraft.employee} onChange={(employee) => setProbationDraft({ ...probationDraft, employee })} options={(employeeQuery.data ?? []).map((item) => [item.id, `${String(item.first_name)} ${String(item.last_name)} (${String(item.employee_number)})`])} required />
              <SelectField label="Supervisor" value={probationDraft.supervisor} onChange={(supervisor) => setProbationDraft({ ...probationDraft, supervisor })} options={(employeeQuery.data ?? []).map((item) => [item.id, `${String(item.first_name)} ${String(item.last_name)}`])} />
              <Field label="Start date" type="date" value={probationDraft.start_date} onChange={(start_date) => setProbationDraft({ ...probationDraft, start_date })} required />
              <Field label="End date" type="date" value={probationDraft.end_date} onChange={(end_date) => setProbationDraft({ ...probationDraft, end_date })} required />
              <Field label="Duration (months)" type="number" min="1" value={probationDraft.duration_months} onChange={(duration_months) => setProbationDraft({ ...probationDraft, duration_months })} required />
              <Field label="Review date" type="date" value={probationDraft.review_date} onChange={(review_date) => setProbationDraft({ ...probationDraft, review_date })} required />
            </div>
            <div className="organization-form-actions"><button className="employee-primary-button" type="submit"><Plus size={14} /> Save review</button></div>
          </form>
        </article>}
        <article className="panel"><Toolbar search={search} setSearch={setSearch} count={resourceRows.length} title="Probation tracking" />
          <RowsTable rows={resourceRows} columns={["employee_name", "employee_last_name", "start_date", "end_date", "supervisor_name", "review_date", "decision"]} labels={["FIRST NAME", "LAST NAME", "START", "END", "SUPERVISOR", "REVIEW", "DECISION"]} render={(item, key) => key === "decision" ? <Status value={item[key]} /> : dateLabel(item[key])} actions={(item) => item.decision === "pending" ? <div className="recruitment-actions"><button className="employee-secondary-button" type="button" onClick={() => void mutate(`/api/v1/recruitment/probation/${item.id}/`, "PATCH", { decision: "confirm", evaluation_comments: "Confirmed after probation review." }, "Employment confirmed.")}>Confirm</button><button className="employee-secondary-button" type="button" onClick={() => { const extended_to = window.prompt("Authorized extension end date (YYYY-MM-DD)"); if (extended_to) void mutate(`/api/v1/recruitment/probation/${item.id}/`, "PATCH", { decision: "extend", extended_to, evaluation_comments: "Probation extension recorded." }, "Probation extended."); }}>Extend</button><button className="employee-secondary-button" type="button" onClick={() => void mutate(`/api/v1/recruitment/probation/${item.id}/`, "PATCH", { decision: "terminate", evaluation_comments: "Employment not confirmed after probation review." }, "Probation decision recorded.")}>Do not confirm</button></div> : null} />
        </article>
      </div>}

      {tab === "settings" && canManage && <div className="recruitment-vertical">
        <article className="panel"><div className="panel-heading"><div><h2>Onboarding templates</h2><p>Reusable task checklists are required before candidates can accept offers.</p></div></div>
          <form className="organization-form" onSubmit={(event) => void submitForm(event, "/api/v1/recruitment/onboarding/templates/", templateDraft, "Onboarding template created.")}>
            <div className="organization-fields"><Field label="Template name" value={templateDraft.name} onChange={(name) => setTemplateDraft({ ...templateDraft, name })} required /><Field label="Description" value={templateDraft.description} onChange={(description) => setTemplateDraft({ ...templateDraft, description })} /></div>
            <div className="organization-form-actions"><button className="employee-primary-button" type="submit"><Plus size={14} /> Create template</button></div>
          </form>
          <div className="recruitment-template-cards">{(templatesQuery.data ?? []).filter(row).map((template) => <div className="recruitment-template-card" key={template.id}><strong>{String(template.name)}</strong><span>{String(template.description ?? "")}</span></div>)}</div>
          <form className="organization-form" onSubmit={(event) => void submitForm(event, "/api/v1/recruitment/onboarding/template-tasks/", {
            ...templateTaskDraft,
            sequence: Math.max(1, ...((templateTasksQuery.data ?? [])
              .filter((task) => task.template === templateTaskDraft.template)
              .map((task) => Number(task.sequence ?? 0) + 1))),
          }, "Onboarding task added.")}>
            <div className="organization-fields">
              <SelectField label="Template" value={templateTaskDraft.template} onChange={(template) => setTemplateTaskDraft({ ...templateTaskDraft, template })} options={(templatesQuery.data ?? []).map((item) => [item.id, String(item.name)])} required />
              <Field label="Task title" value={templateTaskDraft.title} onChange={(title) => setTemplateTaskDraft({ ...templateTaskDraft, title })} required />
              <Field label="Description" value={templateTaskDraft.description} onChange={(description) => setTemplateTaskDraft({ ...templateTaskDraft, description })} />
              <SelectField label="Required document" value={templateTaskDraft.document_type} onChange={(document_type) => setTemplateTaskDraft({ ...templateTaskDraft, document_type })} options={[["", "No document attachment required"], ["identification", "Identity document"], ["academic", "Academic certificate"], ["professional", "Professional certificate"], ["contract", "Employment contract"], ["bank", "Bank details"], ["other", "Other"]]} />
              <label className="organization-field recruitment-check"><input type="checkbox" checked={templateTaskDraft.required} onChange={(event) => setTemplateTaskDraft({ ...templateTaskDraft, required: event.target.checked })} /> Required for conversion</label>
            </div>
            <div className="organization-form-actions"><button className="employee-secondary-button" type="submit"><Plus size={14} /> Add checklist item</button></div>
          </form>
        </article>
        <article className="panel"><div className="panel-heading"><div><h2>Approval workflow stages</h2><p>Configure ordered role approvals for requisitions and offers.</p></div></div>
          <form className="organization-form" onSubmit={(event) => void submitForm(event, "/api/v1/recruitment/workflow-steps/", { ...workflowDraft, sequence: Number(workflowDraft.sequence) }, "Approval stage configured.")}>
            <div className="organization-fields">
              <SelectField label="Workflow" value={workflowDraft.workflow} onChange={(workflow) => setWorkflowDraft({ ...workflowDraft, workflow })} options={[["requisition", "Job requisition"], ["offer", "Job offer"]]} />
              <Field label="Stage sequence" type="number" min="1" value={workflowDraft.sequence} onChange={(sequence) => setWorkflowDraft({ ...workflowDraft, sequence })} required />
              <SelectField label="Approver role" value={workflowDraft.role_code} onChange={(role_code) => setWorkflowDraft({ ...workflowDraft, role_code })} options={["department_manager", "hr_administrator", "hr_officer", "finance_manager", "authorized_approver", "super_administrator"].map((role) => [role, label(role)])} />
            </div>
            <div className="organization-form-actions"><button className="employee-primary-button" type="submit"><Plus size={14} /> Add approval stage</button></div>
          </form>
          <RowsTable rows={workflowQuery.data ?? []} columns={["workflow", "sequence", "role_code"]} labels={["WORKFLOW", "SEQUENCE", "APPROVER ROLE"]} render={(item, key) => key === "workflow" || key === "role_code" ? label(item[key]) : String(item[key] ?? "—")} />
        </article>
        <article className="panel"><div className="panel-heading"><div><h2>Evaluation criteria</h2><p>Define structured, organization-specific screening and interview scorecards.</p></div></div>
          <form className="organization-form" onSubmit={(event) => void createCriterion(event)}>
            <div className="organization-fields">
              <SelectField label="Assessment stage" value={criterionDraft.kind} onChange={(kind) => setCriterionDraft({ ...criterionDraft, kind })} options={[["screening", "Candidate screening"], ["interview", "Interview scorecard"]]} />
              <Field label="Code (unique slug)" value={criterionDraft.code} onChange={(code) => setCriterionDraft({ ...criterionDraft, code })} required />
              <Field label="Criterion name" value={criterionDraft.name} onChange={(name) => setCriterionDraft({ ...criterionDraft, name })} required />
              <Field label="Weight (1–100)" type="number" min="1" max="100" value={criterionDraft.weight} onChange={(weight) => setCriterionDraft({ ...criterionDraft, weight })} required />
              <Field label="Sequence" type="number" min="1" value={criterionDraft.sequence} onChange={(sequence) => setCriterionDraft({ ...criterionDraft, sequence })} required />
              <Field label="Description" value={criterionDraft.description} onChange={(description) => setCriterionDraft({ ...criterionDraft, description })} />
              <label className="organization-field recruitment-check"><input type="checkbox" checked={criterionDraft.required} onChange={(event) => setCriterionDraft({ ...criterionDraft, required: event.target.checked })} /> Required score</label>
            </div>
            <div className="organization-form-actions"><button className="employee-primary-button" type="submit"><Plus size={14} /> Add criterion</button></div>
          </form>
          <RowsTable rows={criteriaQuery.data ?? []} columns={["kind", "code", "name", "weight", "required"]} labels={["STAGE", "CODE", "CRITERION", "WEIGHT", "REQUIRED"]} render={(item, key) => key === "kind" ? label(item[key]) : String(item[key] ?? "—")} />
        </article>
      </div>}

      {resourceQuery.isError && tab !== "overview" && <div className="auth-error" role="alert">Recruitment data could not be loaded. Check your access and try again.</div>}
      {tab === "applications" && screening && <Modal title={`Screen ${String(screening.candidate_name ?? "candidate")}`} onClose={() => setScreening(null)}>
        <form className="organization-form" onSubmit={(event) => void createScreening(event)}>
          <p className="page-subtitle">Use only job-related evidence. Scores must match configured criterion codes and range from 1 to 5; no automatic rejection is applied.</p>
          <div className="organization-fields"><TextField label="Qualifications assessment" value={screenDraft.qualification_assessment} onChange={(qualification_assessment) => setScreenDraft({ ...screenDraft, qualification_assessment })} /><TextField label="Experience assessment" value={screenDraft.experience_assessment} onChange={(experience_assessment) => setScreenDraft({ ...screenDraft, experience_assessment })} /><TextField label="Skill scores (JSON by criterion code)" value={screenDraft.skill_scores} onChange={(skill_scores) => setScreenDraft({ ...screenDraft, skill_scores })} /><TextField label="Screening notes" value={screenDraft.notes} onChange={(notes) => setScreenDraft({ ...screenDraft, notes })} /><SelectField label="Decision" value={screenDraft.decision} onChange={(decision) => setScreenDraft({ ...screenDraft, decision })} options={[["pass", "Pass"], ["hold", "Hold"], ["fail", "Fail"]]} /></div>
          <div className="organization-form-actions"><button className="employee-primary-button" type="submit">Save screening</button></div>
        </form>
      </Modal>}
      {tab === "candidates" && candidateProfile && <Modal title={String(candidateProfile.full_name ?? "Candidate profile")} onClose={() => setCandidateProfile(null)}>
        <dl className="candidate-profile-details">
          <div><dt>Email</dt><dd>{String(candidateProfile.email ?? "—")}</dd></div>
          <div><dt>Phone</dt><dd>{String(candidateProfile.phone ?? "—")}</dd></div>
          <div><dt>Address</dt><dd>{String(candidateProfile.address ?? "—")}</dd></div>
          <div><dt>Nationality</dt><dd>{String(candidateProfile.nationality ?? "—")}</dd></div>
          <div><dt>Education</dt><dd>{formatProfileData(candidateProfile.education)}</dd></div>
          <div><dt>Professional qualifications</dt><dd>{formatProfileData(candidateProfile.professional_qualifications)}</dd></div>
          <div><dt>Work experience</dt><dd>{formatProfileData(candidateProfile.work_experience)}</dd></div>
          <div><dt>Skills</dt><dd>{formatProfileData(candidateProfile.skills)}</dd></div>
        </dl>
      </Modal>}
      {tab === "interviews" && assessment && <Modal title={`Scorecard: ${String(assessment.candidate_name ?? "candidate")}`} onClose={() => setAssessment(null)}>
        <form className="organization-form" onSubmit={(event) => void createAssessment(event)}>
          <p className="page-subtitle">Enter configured criterion codes and scores from 1 to 5. Each panel member submits an individual assessment.</p>
          <div className="organization-fields"><TextField label="Criterion scores (JSON)" value={assessmentDraft.criterion_scores} onChange={(criterion_scores) => setAssessmentDraft({ ...assessmentDraft, criterion_scores })} /><TextField label="Panel feedback" value={assessmentDraft.feedback} onChange={(feedback) => setAssessmentDraft({ ...assessmentDraft, feedback })} /><SelectField label="Recommendation" value={assessmentDraft.recommendation} onChange={(recommendation) => setAssessmentDraft({ ...assessmentDraft, recommendation })} options={["strong_yes", "yes", "hold", "no", "strong_no"].map((value) => [value, label(value)])} /></div>
          <div className="organization-form-actions"><button className="employee-primary-button" type="submit">Save scorecard</button></div>
        </form>
      </Modal>}
    </section>
  );
}

function Metric({ title, value, icon, tone }: { title: string; value: unknown; icon: ReactNode; tone: string }) {
  return <article className="metric-card"><div className="metric-top"><span className="metric-title">{title}</span><span className={`metric-icon metric-${tone}`}>{icon}</span></div><div className="metric-value">{typeof value === "number" ? value.toLocaleString() : "—"}</div><div className="metric-foot">Live recruitment records</div></article>;
}

function Status({ value }: { value: unknown }) {
  return <span className={`recruitment-status recruitment-status-${typeof value === "string" ? value : "unknown"}`}>{label(value)}</span>;
}

function Toolbar({ search, setSearch, count, title }: { search: string; setSearch: (value: string) => void; count: number; title: string }) {
  return <div className="panel-heading recruitment-toolbar"><div><h2>{title}</h2><p>{count} records</p></div><label className="recruitment-search"><Search size={14} /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search records" /></label></div>;
}

function Field({ label, value, onChange, type = "text", required, min, max, step, placeholder, wide }: {
  label: string; value: string; onChange: (value: string) => void; type?: string;
  required?: boolean; min?: string; max?: string; step?: string; placeholder?: string; wide?: boolean;
}) {
  return <label className={`organization-field ${wide ? "is-wide" : ""}`}>{label}<input type={type} value={value} onChange={(event) => onChange(event.target.value)} required={required} min={min} max={max} step={step} placeholder={placeholder} /></label>;
}

function TextField({ label, value, onChange, required }: { label: string; value: string; onChange: (value: string) => void; required?: boolean }) {
  return <label className="organization-field">{label}<textarea value={value} onChange={(event) => onChange(event.target.value)} required={required} /></label>;
}

function SelectField({ label, value, onChange, options, required }: {
  label: string; value: string; onChange: (value: string) => void; options: Array<[string, string]>; required?: boolean;
}) {
  return <label className="organization-field">{label}<select value={value} onChange={(event) => onChange(event.target.value)} required={required}><option value="">Select…</option>{options.map(([key, name]) => <option value={key} key={key}>{name}</option>)}</select></label>;
}

function RowsTable({ rows, columns, labels, render, actions }: {
  rows: unknown[];
  columns: string[];
  labels: string[];
  render: (item: Row, key: string) => ReactNode;
  actions?: (item: Row) => ReactNode;
}) {
  const data = rows.filter(row);
  return <div className="table-scroll"><table><thead><tr>{labels.map((header) => <th key={header}>{header}</th>)}{actions && <th>ACTIONS</th>}</tr></thead><tbody>{data.map((item) => <tr key={item.id}>{columns.map((key) => <td key={key}>{render(item, key)}</td>)}{actions && <td>{actions(item)}</td>}</tr>)}</tbody></table>{!data.length && <div className="employee-state compact">No records to display.</div>}</div>;
}

function Modal({ title, children, onClose }: { title: string; children: ReactNode; onClose: () => void }) {
  return <div className="recruitment-modal-backdrop" role="presentation" onClick={onClose}><section className="panel recruitment-modal" role="dialog" aria-modal="true" aria-label={title} onClick={(event) => event.stopPropagation()}><div className="panel-heading"><h2>{title}</h2><button className="employee-secondary-button" type="button" onClick={onClose}>Close</button></div>{children}</section></div>;
}
