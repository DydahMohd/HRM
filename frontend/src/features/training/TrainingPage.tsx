import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, Award, CheckCircle2, Clock3, Users } from "lucide-react";
import { useState, type FormEvent, type ReactNode } from "react";
import { useAuth } from "../auth/AuthContext";

type Dashboard = {
  published_courses: number;
  enrollments: number;
  requested: number;
  active: number;
  completed: number;
  completion_rate: number | null;
  overdue: number;
};
type Course = { id: string; title: string; code: string; category: string; provider: string; delivery_method: string; duration_hours: string; status: string };
type Enrollment = { id: string; employee: string; employee_name: string; is_self: boolean; course: string; course_title: string; status: string; progress: number; due_date: string | null; notes: string };
type Certificate = { id: string; enrollment: string; certificate_number: string; issued_on: string; expires_on: string | null; verification_url: string };
type Page<T> = { count: number; results: T[] };

function errorText(error: unknown) {
  return error instanceof Error ? error.message : "Could not load training data.";
}

export function TrainingQueryState({ loading, error, empty, label, children }: {
  loading: boolean;
  error?: unknown;
  empty?: boolean;
  label: string;
  children: ReactNode;
}) {
  if (loading) return <p className="employee-state" role="status">Loading {label}…</p>;
  if (error) return <p className="auth-error" role="alert">{errorText(error)}</p>;
  if (empty) return <p className="employee-state">No {label} yet.</p>;
  return children;
}

export function TrainingDashboardCards({ dashboard }: { dashboard: Dashboard }) {
  return <section className="metric-grid" aria-label="Training summary">
    <article className="metric-card"><BookOpen size={18} /><span>Published courses</span><strong>{dashboard.published_courses}</strong></article>
    <article className="metric-card"><Users size={18} /><span>Enrollments</span><strong>{dashboard.enrollments}</strong></article>
    <article className="metric-card"><Clock3 size={18} /><span>Active training</span><strong>{dashboard.active}</strong></article>
    <article className="metric-card"><CheckCircle2 size={18} /><span>Completed</span><strong>{dashboard.completed}</strong></article>
    <article className="metric-card"><Award size={18} /><span>Completion rate</span><strong>{dashboard.completion_rate == null ? "—" : `${dashboard.completion_rate.toFixed(1)}%`}</strong></article>
    <article className="metric-card"><Clock3 size={18} /><span>Overdue</span><strong>{dashboard.overdue}</strong></article>
  </section>;
}

export function CourseCatalogue({
  courses, canManage, pendingId, onEnroll, onPublish, onArchive,
}: {
  courses: Course[];
  canManage: boolean;
  pendingId?: string;
  onEnroll: (course: Course) => void;
  onPublish: (course: Course) => void;
  onArchive: (course: Course) => void;
}) {
  if (!courses.length) return <p className="employee-state">No courses are available yet.</p>;
  return <div className="data-table-wrap"><table className="data-table"><thead><tr><th>Course</th><th>Category</th><th>Provider</th><th>Delivery</th><th>Duration</th><th>Status</th><th>Action</th></tr></thead><tbody>
    {courses.map((course) => <tr key={course.id}>
      <td><strong>{course.title}</strong><br /><small>{course.code}</small></td><td>{course.category || "General"}</td><td>{course.provider || "Internal"}</td><td>{course.delivery_method}</td><td>{course.duration_hours} h</td><td>{course.status}</td>
      <td>{canManage ? <div className="training-actions">{course.status === "draft" && <button className="employee-secondary-button" disabled={pendingId === course.id} onClick={() => onPublish(course)}>Publish</button>}{course.status === "published" && <button className="employee-secondary-button" disabled={pendingId === course.id} onClick={() => onArchive(course)}>Archive</button>}</div> : course.status === "published" && <button className="employee-secondary-button" disabled={pendingId === course.id} onClick={() => onEnroll(course)}>Request enrollment</button>}</td>
    </tr>)}
  </tbody></table></div>;
}

export function EnrollmentRows({
  enrollments, canManage, busyId, onApprove, onReject, onProgress, onFail,
}: {
  enrollments: Enrollment[];
  canManage: boolean;
  busyId?: string;
  onApprove: (item: Enrollment) => void;
  onReject: (item: Enrollment) => void;
  onProgress: (item: Enrollment, value: number) => void;
  onFail: (item: Enrollment) => void;
}) {
  if (!enrollments.length) return <p className="employee-state">No training enrollments yet.</p>;
  return <div className="data-table-wrap"><table className="data-table"><thead><tr><th>Course</th><th>Employee</th><th>Status</th><th>Progress</th><th>Due date</th><th>Action</th></tr></thead><tbody>
    {enrollments.map((item) => <tr key={item.id}><td><strong>{item.course_title}</strong></td><td>{item.employee_name}</td><td>{item.status.replaceAll("_", " ")}</td><td><div className="training-progress"><progress max={100} value={item.progress} aria-label={`${item.course_title} progress`} /><span>{item.progress}%</span></div></td><td>{item.due_date || "—"}</td><td>
      {canManage && item.status === "requested" ? <div className="training-actions"><button className="employee-secondary-button" disabled={busyId === item.id} onClick={() => onApprove(item)}>Approve</button><button className="employee-secondary-button is-danger" disabled={busyId === item.id} onClick={() => onReject(item)}>Reject</button></div> : (canManage || item.is_self) && ["approved", "in progress"].includes(item.status.replaceAll("_", " ")) ? <div className="training-actions">{(canManage || item.is_self) && <button className="employee-secondary-button" disabled={busyId === item.id} onClick={() => onProgress(item, Math.min(item.progress + 10, 100))}>Update progress</button>}{canManage && <button className="employee-secondary-button is-danger" disabled={busyId === item.id} onClick={() => onFail(item)}>Mark failed</button>}</div> : null}
    </td></tr>)}
  </tbody></table></div>;
}

export function TrainingPage() {
  const { apiRequest, session } = useAuth();
  const queryClient = useQueryClient();
  const [courseTitle, setCourseTitle] = useState("");
  const [courseCode, setCourseCode] = useState("");
  const canManage = session?.user.roles.some((role) => ["HR Administrator", "HR Officer"].includes(role)) ?? false;
  const dashboard = useQuery({ queryKey: ["training-dashboard"], queryFn: () => apiRequest("/api/v1/training/dashboard/") as Promise<Dashboard> });
  const courses = useQuery({ queryKey: ["training-courses"], queryFn: () => apiRequest("/api/v1/training/courses/?page_size=100") as Promise<Page<Course>> });
  const enrollments = useQuery({ queryKey: ["training-enrollments"], queryFn: () => apiRequest("/api/v1/training/enrollments/?page_size=100") as Promise<Page<Enrollment>> });
  const certificates = useQuery({ queryKey: ["training-certificates"], queryFn: () => apiRequest("/api/v1/training/certificates/?page_size=100") as Promise<Page<Certificate>> });
  const mutation = useMutation({
    mutationFn: async ({ path, method, body }: { path: string; method: string; body?: unknown }) => apiRequest(path, {
      method,
      headers: { "Content-Type": "application/json" },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    }),
    onSuccess: async (_data, variables) => {
      await queryClient.invalidateQueries({ predicate: (query) => typeof query.queryKey[0] === "string" && query.queryKey[0].startsWith("training-") });
      if (variables.path === "/api/v1/training/courses/" && variables.method === "POST") {
        setCourseTitle("");
        setCourseCode("");
      }
    },
  });
  const busyId = mutation.isPending ? (mutation.variables?.path.match(/([0-9a-f-]{36})/)?.[1] ?? "") : undefined;

  function createCourse(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    mutation.mutate({ path: "/api/v1/training/courses/", method: "POST", body: { title: courseTitle, code: courseCode, status: "draft" } });
  }

  const firstError = dashboard.error ?? courses.error ?? enrollments.error ?? certificates.error;
  return <main className="page-stack">
    <section className="page-heading"><div><p className="eyebrow">Phase 10</p><h1>Training &amp; Development</h1><p className="muted">Browse courses, track progress, review requests, and find certificates.</p></div></section>
    {dashboard.isLoading ? <p className="employee-state" role="status">Loading training dashboard…</p> : dashboard.data && <TrainingDashboardCards dashboard={dashboard.data} />}
    {firstError && <p className="auth-error" role="alert">{errorText(firstError)} {errorText(firstError).includes("403") ? "Your account does not have training access." : ""}</p>}
    {mutation.error && <p className="auth-error" role="alert">{errorText(mutation.error)}</p>}
    {canManage && <section className="panel"><div className="panel-heading"><div><h2>Add a course</h2><p className="muted">New courses start as drafts and must be published by a training administrator.</p></div></div><form className="training-course-form" onSubmit={(event) => void createCourse(event)}><label>Course title<input required value={courseTitle} onChange={(event) => setCourseTitle(event.target.value)} /></label><label>Course code<input required value={courseCode} onChange={(event) => setCourseCode(event.target.value)} /></label><button className="employee-primary-button" disabled={mutation.isPending}>Create draft</button></form></section>}
    <section className="panel"><div className="panel-heading"><div><h2>Course catalogue</h2><p className="muted">Published courses are available for enrollment.</p></div></div>{courses.isLoading ? <p className="employee-state" role="status">Loading courses…</p> : courses.data && <CourseCatalogue courses={courses.data.results ?? []} canManage={canManage} pendingId={busyId} onEnroll={(course) => void mutation.mutate({ path: "/api/v1/training/enrollments/create-self/", method: "POST", body: { course: course.id } })} onPublish={(course) => void mutation.mutate({ path: `/api/v1/training/courses/${course.id}/`, method: "PATCH", body: { status: "published" } })} onArchive={(course) => void mutation.mutate({ path: `/api/v1/training/courses/${course.id}/archive/`, method: "POST", body: {} })} />}</section>
    <section className="panel"><div className="panel-heading"><div><h2>{canManage ? "Enrollment requests and progress" : "My training progress"}</h2><p className="muted">Requested enrollments require administrator approval before progress can be recorded.</p></div></div>{enrollments.isLoading ? <p className="employee-state" role="status">Loading enrollments…</p> : enrollments.data && <EnrollmentRows enrollments={canManage ? enrollments.data.results ?? [] : (enrollments.data.results ?? []).filter((item) => item.is_self)} canManage={canManage} busyId={busyId} onApprove={(item) => void mutation.mutate({ path: `/api/v1/training/enrollments/${item.id}/approve/`, method: "POST", body: { comment: "Approved by training administrator." } })} onReject={(item) => void mutation.mutate({ path: `/api/v1/training/enrollments/${item.id}/reject/`, method: "POST", body: { comment: "Request reviewed by training administrator." } })} onProgress={(item, progress) => void mutation.mutate({ path: `/api/v1/training/enrollments/${item.id}/progress-update/`, method: "POST", body: { progress } })} onFail={(item) => void mutation.mutate({ path: `/api/v1/training/enrollments/${item.id}/mark-failed/`, method: "POST", body: { reason: "Marked failed after training review." } })} />}</section>
    <section className="panel"><div className="panel-heading"><div><h2>Certificates</h2><p className="muted">Issued certificates for completed courses.</p></div></div>{certificates.isLoading ? <p className="employee-state" role="status">Loading certificates…</p> : (certificates.data?.results.length ?? 0) === 0 ? <p className="employee-state">No certificates have been issued yet.</p> : <div className="data-table-wrap"><table className="data-table"><thead><tr><th>Certificate number</th><th>Issued</th><th>Expires</th><th>Verification</th></tr></thead><tbody>{certificates.data?.results.map((certificate) => <tr key={certificate.id}><td>{certificate.certificate_number}</td><td>{certificate.issued_on}</td><td>{certificate.expires_on || "—"}</td><td>{certificate.verification_url ? <a href={certificate.verification_url} target="_blank" rel="noreferrer">Verify</a> : "—"}</td></tr>)}</tbody></table></div>}</section>
  </main>;
}
