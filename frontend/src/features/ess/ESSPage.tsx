import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { NavLink } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";

type Dashboard = {
  employee: { name: string; employee_number: string; department: string | null; position: string | null; manager: string | null; status: string; hire_date: string };
  attendance: { today: { status: string; clock_in_at: string | null; clock_out_at: string | null; net_working_minutes: number; overtime_minutes: number } | null; recent_days: number };
  leave: { pending: number; recent: Array<{ id: string; status: string; start_date: string; end_date: string; total_days: string; leave_type__name: string }> };
  latest_payroll: { period: string; status: string; net_salary: string } | null;
  latest_performance: { cycle: string; status: string; rating: string | null } | null;
  objectives: Array<{ id: string; title: string; progress: string; status: string; due_date: string | null }>;
  training: Array<{ id: string; status: string; progress: number; due_date: string | null; course__title: string }>;
  notifications: Array<{ id: string; source: string; message: string; read: boolean }>;
  pending_tasks: number;
  requests: Array<{ request_number: string; status: string }>;
};

const panels = [
  ["My Attendance", "/attendance"], ["My Leave", "/leave"], ["My Payroll", "/ess#payroll"],
  ["My Performance", "/performance"], ["My Training", "/training"], ["My profile", "/ess#profile"],
  ["My requests", "/ess#requests"], ["Announcements", "/ess#announcements"],
];

export function ESSShortcutGrid() {
  return <section className="ess-shortcuts" aria-label="Employee services">{panels.map(([label, href]) => <a key={label} href={href}>{label}<span aria-hidden="true">→</span></a>)}</section>;
}

export function ESSEmployeeSummary({ employee, pendingTasks }: { employee: Dashboard["employee"]; pendingTasks: number }) {
  return <section className="ess-welcome"><div><p className="eyebrow">Welcome back</p><h2>{employee.name}</h2><p>{employee.employee_number} · {employee.department ?? "Department not assigned"} · {employee.position ?? "Position not assigned"}</p><p>Manager: {employee.manager ?? "Not assigned"} · Status: {employee.status}</p></div><span className="ess-stat"><strong>{pendingTasks}</strong><small>Items needing attention</small></span></section>;
}

export function ESSPage() {
  const { apiRequest, apiFileRequest, session } = useAuth();
  const queryClient = useQueryClient();
  const [changes, setChanges] = useState('{"preferred_name":""}');
  const [documentType, setDocumentType] = useState("employment_confirmation");
  const [notice, setNotice] = useState("");
  const [reviewComments, setReviewComments] = useState<Record<string, string>>({});
  const canReview = session?.user.roles.some((role) => ["HR Administrator", "HR Officer"].includes(role)) ?? false;
  const dashboard = useQuery({ queryKey: ["ess-dashboard"], queryFn: async () => await apiRequest("/api/v1/ess/dashboard/") as Dashboard });
  const profile = useQuery({ queryKey: ["ess-profile"], queryFn: async () => await apiRequest("/api/v1/ess/profile/") as Record<string, unknown> });
  const announcements = useQuery({ queryKey: ["ess-announcements"], queryFn: async () => await apiRequest("/api/v1/ess/announcements/") as { results?: Array<{ id: string; title: string; body: string; acknowledged: boolean; requires_acknowledgement: boolean }> } });
  const payroll = useQuery({ queryKey: ["ess-payroll"], queryFn: async () => await apiRequest("/api/v1/ess/payroll/") as { results: Array<{ id: string; year: number; month: number; payment_date: string; run_status: string; payment_status: string; gross_salary: string; net_salary: string; paye: string; employee_pension: string; employee_deductions: string; payslip_available: boolean }> } });
  const requests = useQuery({ queryKey: ["ess-requests"], queryFn: async () => await apiRequest("/api/v1/ess/requests/") as Record<string, Array<Record<string, unknown>>> });
  const profileQueue = useQuery({ queryKey: ["ess-hr-profile-queue"], queryFn: async () => await apiRequest("/api/v1/ess/profile-change-requests/") as { results?: Array<Record<string, unknown>> }, enabled: canReview });
  const documentQueue = useQuery({ queryKey: ["ess-hr-document-queue"], queryFn: async () => await apiRequest("/api/v1/ess/document-requests/") as { results?: Array<Record<string, unknown>> }, enabled: canReview });
  const generalQueue = useQuery({ queryKey: ["ess-hr-general-queue"], queryFn: async () => await apiRequest("/api/v1/ess/general-requests/") as { results?: Array<Record<string, unknown>> }, enabled: canReview });
  const mutation = useMutation({ mutationFn: async ({ path, body }: { path: string; body: unknown }) => await apiRequest(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }), onSuccess: async () => { setNotice("Your request was submitted."); await queryClient.invalidateQueries({ predicate: (query) => typeof query.queryKey[0] === "string" && query.queryKey[0].startsWith("ess-") }); } });
  const data = dashboard.data;

  function submitProfileChange(event: React.FormEvent) {
    event.preventDefault();
    void (async () => {
      try {
        const created = await apiRequest("/api/v1/ess/profile-change-requests/", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ proposed_changes: JSON.parse(changes) }) }) as { id: string };
        await apiRequest(`/api/v1/ess/profile-change-requests/${created.id}/submit/`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
        setNotice("Your profile change was submitted for HR review.");
        await queryClient.invalidateQueries({ queryKey: ["ess-requests"] });
      } catch { setNotice("Profile change could not be submitted. Check the fields and try again."); }
    })();
  }

  async function downloadPrivateFile(path: string, filename: string) {
    try {
      const blob = await apiFileRequest(path);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      link.click();
      URL.revokeObjectURL(url);
    } catch {
      setNotice("This private document is not available.");
    }
  }

  async function markNotificationRead(source: string, id: string) {
    try {
      await apiRequest("/api/v1/ess/notifications/", { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ source, id }) });
      await queryClient.invalidateQueries({ queryKey: ["ess-dashboard"] });
    } catch { setNotice("The notification could not be updated."); }
  }

  return <main className="page-stack ess-page">
    <section className="page-heading"><div><p className="eyebrow">Employee workspace</p><h1>My SmartHR</h1><p className="muted">Your employment information and HR activities in one place.</p></div></section>
    {dashboard.isLoading && <p className="employee-state" role="status">Loading your dashboard…</p>}
    {dashboard.error && <p role="alert" className="auth-error">Could not load your self-service dashboard.</p>}
    {data && <>
      <ESSEmployeeSummary employee={data.employee} pendingTasks={data.pending_tasks} />
      <ESSShortcutGrid />
      <section className="ess-cards">
        <article className="panel-card"><h2>Today’s attendance</h2><p>{data.attendance.today?.status ?? "No attendance record yet"}</p><p>{data.attendance.today?.clock_in_at ? new Date(data.attendance.today.clock_in_at).toLocaleTimeString() : "Not clocked in"}{data.attendance.today?.clock_out_at ? ` · ${new Date(data.attendance.today.clock_out_at).toLocaleTimeString()}` : ""}</p><NavLink to="/attendance">Open attendance</NavLink></article>
        <article className="panel-card"><h2>Leave</h2><p>{data.leave.pending} pending requests</p><NavLink to="/leave">Review leave activity</NavLink></article>
        <article className="panel-card"><h2>Latest payslip</h2>{data.latest_payroll ? <><p>{data.latest_payroll.period} · {data.latest_payroll.status}</p><strong>{data.latest_payroll.net_salary}</strong></> : <p>No payroll record is available.</p>}<a href="#payroll">View payslips</a></article>
        <article className="panel-card"><h2>Latest performance review</h2>{data.latest_performance ? <p>{data.latest_performance.cycle} · {data.latest_performance.status}{data.latest_performance.rating ? ` · ${data.latest_performance.rating}` : ""}</p> : <p>No released review is available.</p>}<NavLink to="/performance">Open performance</NavLink></article>
      </section>
      <section className="panel-card"><h2>My objectives</h2>{data.objectives.length ? <ul>{data.objectives.map((item) => <li key={item.id}>{item.title} · {item.progress}% · {item.status}</li>)}</ul> : <p className="muted">No objectives are assigned.</p>}</section>
      <section className="panel-card"><h2>My training</h2>{data.training.length ? <ul>{data.training.map((item) => <li key={item.id}>{item.course__title} · {item.status} · {item.progress}%</li>)}</ul> : <p className="muted">No training activities are assigned.</p>}<NavLink to="/training">Browse training</NavLink></section>
    </>}
    <section id="profile" className="panel-card"><h2>My profile</h2>{profile.isLoading ? <p>Loading profile…</p> : profile.data && <dl className="ess-profile">{["employee_number", "first_name", "middle_name", "last_name", "preferred_name", "date_of_birth", "gender", "nationality", "marital_status", "hire_date", "employment_type", "status", "department", "position", "manager"].map((key) => <div key={key}><dt>{key.replaceAll("_", " ")}</dt><dd>{String(profile.data[key] ?? "—")}</dd></div>)}</dl>}<h3>My private documents</h3>{Array.isArray(profile.data?.documents) && profile.data.documents.length ? <ul>{(profile.data.documents as Array<{ id: string; name: string; download: string }>).map((file) => <li key={file.id}>{file.name} <button type="button" onClick={() => void downloadPrivateFile(file.download, file.name)}>Download</button></li>)}</ul> : <p className="muted">No released documents are available.</p>}<h3>Request a profile update</h3><p className="muted">Changes are sent to HR for review. Protected employment and compensation fields cannot be changed here.</p><form onSubmit={submitProfileChange} className="ess-form"><label>Requested changes (JSON)<textarea value={changes} onChange={(event) => setChanges(event.target.value)} rows={3} /></label><button type="submit" disabled={mutation.isPending}>Submit profile change</button></form></section>
    <section id="payroll" className="panel-card"><h2>My payroll</h2>{payroll.data?.results.length ? <div className="ess-table-wrap"><table><thead><tr><th>Period</th><th>Payment date</th><th>Payment status</th><th>Gross</th><th>Tax</th><th>Employee pension</th><th>Deductions</th><th>Net pay</th><th>Payslip</th></tr></thead><tbody>{payroll.data.results.map((row) => <tr key={row.id}><td>{row.year}-{String(row.month).padStart(2, "0")} · {row.run_status}</td><td>{row.payment_date}</td><td>{row.payment_status}</td><td>{row.gross_salary}</td><td>{row.paye}</td><td>{row.employee_pension}</td><td>{row.employee_deductions}</td><td>{row.net_salary}</td><td>{row.payslip_available ? <button type="button" onClick={() => void downloadPrivateFile(`/api/v1/payroll/runs/${row.id}/payslip/`, `payslip-${row.id}.pdf`)}>Download PDF</button> : "Not published"}</td></tr>)}</tbody></table></div> : <p className="muted">No payslips have been published for your account.</p>}</section>
    <section id="requests" className="panel-card"><h2>Request centre</h2>{notice && <p role="status">{notice}</p>}<form className="ess-form" onSubmit={(event) => { event.preventDefault(); const form = new FormData(event.currentTarget); mutation.mutate({ path: "/api/v1/ess/document-requests/", body: { document_type: form.get("document_type"), details: form.get("details") } }); }}><label>HR letter<select name="document_type" value={documentType} onChange={(event) => setDocumentType(event.target.value)}><option value="employment_confirmation">Employment confirmation</option><option value="salary_confirmation">Salary confirmation</option><option value="introduction">Introduction letter</option><option value="other">Other HR letter</option></select></label><label>Details<textarea name="details" rows={2} /></label><button disabled={mutation.isPending}>Request letter</button></form><form className="ess-form" onSubmit={(event) => { event.preventDefault(); const form = new FormData(event.currentTarget); mutation.mutate({ path: "/api/v1/ess/general-requests/", body: { subject: form.get("subject"), description: form.get("description"), category: "general" } }); }}><label>General HR inquiry<input name="subject" required maxLength={180} /></label><label>Description<textarea name="description" required rows={2} /></label><button disabled={mutation.isPending}>Send inquiry</button></form>{requests.data && Object.entries(requests.data).map(([key, values]) => <div key={key}><h3>{key.replaceAll("_", " ")}</h3>{values.length ? <ul>{values.slice(0, 8).map((value, index) => <li key={String(value.id ?? index)}>{String(value.request_number ?? value.id)} · {String(value.status)} · {String(value.reviewer_comment ?? value.review_reason ?? "")}</li>)}</ul> : <p className="muted">No records.</p>}</div>)}</section>
    <section id="announcements" className="panel-card"><h2>Announcements</h2>{announcements.isLoading ? <p>Loading announcements…</p> : announcements.data?.results?.length ? announcements.data.results.map((item) => <article key={item.id}><h3>{item.title}</h3><p>{item.body}</p>{item.requires_acknowledgement && !item.acknowledged && <button onClick={() => mutation.mutate({ path: `/api/v1/ess/announcements/${item.id}/acknowledge/`, body: {} })}>Acknowledge</button>}</article>) : <p className="muted">There are no current announcements.</p>}</section>
    {canReview && <section className="panel-card"><h2>Publish an announcement</h2><form className="ess-form" onSubmit={async (event) => { event.preventDefault(); const form = new FormData(event.currentTarget); try { const result = await apiRequest("/api/v1/ess/announcements/", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ title: form.get("title"), body: form.get("body"), requires_acknowledgement: form.get("requires_acknowledgement") === "on" }) }) as { id: string }; await apiRequest(`/api/v1/ess/announcements/${result.id}/publish/`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }); setNotice("Announcement published."); await queryClient.invalidateQueries({ queryKey: ["ess-announcements"] }); } catch { setNotice("Announcement could not be published."); } }}><label>Title<input name="title" maxLength={180} required /></label><label>Message<textarea name="body" maxLength={10000} rows={3} required /></label><label><input name="requires_acknowledgement" type="checkbox" /> Require employee acknowledgement</label><button type="submit">Publish announcement</button></form></section>}
    <section className="panel-card"><h2>Recent notifications</h2>{data?.notifications.length ? <ul>{data.notifications.map((item) => <li key={`${item.source}-${item.id}`}>{item.message} · {item.read ? "Read" : <><span>Unread</span> <button type="button" onClick={() => void markNotificationRead(item.source, item.id)}>Mark read</button></>}</li>)}</ul> : <p className="muted">No notifications are available.</p>}</section>
    {canReview && <section className="panel-card"><h2>HR review queue</h2><p className="muted">Profile and letter requests are reviewed here. Letter issuance must reference an existing private employee document.</p>{profileQueue.data?.results?.map((row) => <article key={String(row.id)} className="ess-review-row"><strong>{String(row.request_number)} · Profile change ({String(row.status)})</strong><pre>{JSON.stringify(row.proposed_changes, null, 2)}</pre><input aria-label="Review comment" placeholder="Required decision comment" value={reviewComments[String(row.id)] ?? ""} onChange={(event) => setReviewComments((current) => ({ ...current, [String(row.id)]: event.target.value }))} /><button type="button" onClick={() => mutation.mutate({ path: `/api/v1/ess/profile-change-requests/${row.id}/review/`, body: { decision: "approved", comment: reviewComments[String(row.id)] ?? "" } })}>Approve</button><button type="button" onClick={() => mutation.mutate({ path: `/api/v1/ess/profile-change-requests/${row.id}/review/`, body: { decision: "rejected", comment: reviewComments[String(row.id)] ?? "" } })}>Reject</button></article>)}{documentQueue.data?.results?.map((row) => { const files = Array.isArray(row.available_documents) ? row.available_documents as Array<{ id: string; name: string }> : []; return <article key={String(row.id)} className="ess-review-row"><strong>{String(row.request_number)} · Letter request ({String(row.status)})</strong><p>{String(row.document_type)} · {String(row.details ?? "")}</p><input aria-label="Review comment" placeholder="Required HR comment" value={reviewComments[String(row.id)] ?? ""} onChange={(event) => setReviewComments((current) => ({ ...current, [String(row.id)]: event.target.value }))} /><button type="button" onClick={() => mutation.mutate({ path: `/api/v1/ess/document-requests/${row.id}/review/`, body: { decision: "approved", comment: reviewComments[String(row.id)] ?? "" } })}>Approve</button>{row.status === "approved" && <><select aria-label="Existing employee document" id={`ess-issued-${String(row.id)}`}><option value="">Choose an existing private document</option>{files.map((file) => <option key={file.id} value={file.id}>{file.name}</option>)}</select><button type="button" onClick={() => { const issued_document = (document.getElementById(`ess-issued-${String(row.id)}`) as HTMLSelectElement | null)?.value; mutation.mutate({ path: `/api/v1/ess/document-requests/${row.id}/review/`, body: { decision: "issued", comment: reviewComments[String(row.id)] ?? "", issued_document } }); }}>Issue linked document</button></>}<button type="button" onClick={() => mutation.mutate({ path: `/api/v1/ess/document-requests/${row.id}/review/`, body: { decision: "rejected", comment: reviewComments[String(row.id)] ?? "" } })}>Reject</button></article>; })}{generalQueue.data?.results?.map((row) => <article key={String(row.id)} className="ess-review-row"><strong>{String(row.request_number)} · {String(row.subject)} ({String(row.status)})</strong><p>{String(row.description)}</p><input aria-label="Review comment" placeholder="Required HR comment" value={reviewComments[String(row.id)] ?? ""} onChange={(event) => setReviewComments((current) => ({ ...current, [String(row.id)]: event.target.value }))} /><button type="button" onClick={() => mutation.mutate({ path: `/api/v1/ess/general-requests/${row.id}/review/`, body: { decision: "under_review", comment: reviewComments[String(row.id)] ?? "" } })}>Take review</button><button type="button" onClick={() => mutation.mutate({ path: `/api/v1/ess/general-requests/${row.id}/review/`, body: { decision: "closed", comment: reviewComments[String(row.id)] ?? "" } })}>Close</button></article>)}{!profileQueue.data?.results?.length && !documentQueue.data?.results?.length && !generalQueue.data?.results?.length && <p className="muted">No ESS requests are waiting.</p>}</section>}
  </main>;
}
