import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, Download, Filter, Plus, Search, Users, X } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { EmployeeAvatar } from "./EmployeeAvatar";
import {
  fetchAllEmployees,
  fetchContractNotifications,
  fetchDepartments,
  fetchEmployees,
  type EmployeeFilters,
  type EmployeeStatus,
  type EmploymentType,
} from "./employeesApi";
import { useAuth } from "../auth/AuthContext";

const STATUSES: Array<{ value: EmployeeStatus; label: string }> = [
  { value: "active", label: "Active" },
  { value: "on_leave", label: "On leave" },
  { value: "inactive", label: "Inactive" },
  { value: "suspended", label: "Suspended" },
  { value: "terminated", label: "Terminated" },
  { value: "resigned", label: "Resigned" },
  { value: "retired", label: "Retired" },
];

const EMPLOYMENT_TYPES: Array<{ value: EmploymentType; label: string }> = [
  { value: "full_time", label: "Full time" },
  { value: "part_time", label: "Part time" },
  { value: "fixed_term", label: "Fixed term" },
  { value: "temporary", label: "Temporary" },
  { value: "contractor", label: "Contractor" },
  { value: "intern", label: "Intern" },
];

function csvCell(value: string | null) {
  let safe = value ?? "";
  if (/^[=+\-@\t\r]/.test(safe)) safe = `'${safe}`;
  return `"${safe.replaceAll('"', '""')}"`;
}

function downloadCsv(rows: Awaited<ReturnType<typeof fetchAllEmployees>>) {
  const columns = [
    ["Employee ID", (row: (typeof rows)[number]) => row.employee_number],
    ["Full name", (row: (typeof rows)[number]) => row.full_name],
    ["Department", (row: (typeof rows)[number]) => row.department],
    ["Job title", (row: (typeof rows)[number]) => row.position],
    ["Employment type", (row: (typeof rows)[number]) => row.employment_type],
    ["Status", (row: (typeof rows)[number]) => row.status],
    ["Joining date", (row: (typeof rows)[number]) => row.hire_date],
    ["Email", (row: (typeof rows)[number]) => row.email],
    ["Phone", (row: (typeof rows)[number]) => row.phone],
  ] as const;
  const csv = [
    columns.map(([label]) => csvCell(label)).join(","),
    ...rows.map((row) => columns.map(([, get]) => csvCell(get(row))).join(",")),
  ].join("\r\n");
  const url = URL.createObjectURL(new Blob([`\uFEFF${csv}`], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "smarthr-employees.csv";
  link.click();
  URL.revokeObjectURL(url);
}

function statusLabel(status: string) {
  return STATUSES.find((item) => item.value === status)?.label ?? status;
}

function employmentLabel(type: string) {
  return EMPLOYMENT_TYPES.find((item) => item.value === type)?.label ?? type;
}

export function EmployeesPage() {
  const { apiRequest, session } = useAuth();
  const queryClient = useQueryClient();
  const [filters, setFilters] = useState<EmployeeFilters>({
    page: 1,
    ordering: "last_name",
  });
  const [draft, setDraft] = useState<EmployeeFilters>(filters);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string | null>(null);
  const [showFilters, setShowFilters] = useState(false);
  const [notificationError, setNotificationError] = useState<string | null>(null);
  const [markingNotification, setMarkingNotification] = useState<string | null>(null);
  const canCreate = session?.user.roles.some((role) =>
    ["Super Administrator", "HR Administrator", "HR Officer"].includes(role),
  ) ?? false;
  const canReadContact = session?.user.roles.some((role) =>
    ["Super Administrator", "HR Administrator", "HR Officer", "Department Manager", "Employee"].includes(role),
  ) ?? false;
  const employeeQuery = useQuery({
    queryKey: ["employees", filters],
    queryFn: ({ signal }) => fetchEmployees(apiRequest, filters, signal),
  });
  const departmentQuery = useQuery({
    queryKey: ["employee-departments"],
    queryFn: ({ signal }) => fetchDepartments(apiRequest, signal),
  });
  const canSeeContracts = session?.user.roles.some((role) =>
    ["Super Administrator", "HR Administrator", "HR Officer", "Department Manager", "Employee"].includes(role),
  ) ?? false;
  const notificationQuery = useQuery({
    queryKey: ["employee-contract-notifications"],
    queryFn: ({ signal }) => fetchContractNotifications(apiRequest, signal),
    enabled: canSeeContracts,
  });

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFilters({ ...draft, page: 1 });
    setShowFilters(false);
  }

  function clearFilters() {
    const cleared: EmployeeFilters = { page: 1, ordering: "last_name" };
    setDraft(cleared);
    setFilters(cleared);
  }

  function toggleSort(ordering: string) {
    const next = filters.ordering === ordering ? `-${ordering}` : ordering;
    setDraft({ ...draft, ordering: next, page: 1 });
    setFilters({ ...filters, ordering: next, page: 1 });
  }

  async function exportDirectory() {
    setExportError(null);
    setExporting(true);
    try {
      const rows = await fetchAllEmployees(apiRequest, {
        search: filters.search,
        department: filters.department,
        status: filters.status,
        employment_type: filters.employment_type,
        hire_date_from: filters.hire_date_from,
        hire_date_to: filters.hire_date_to,
        ordering: filters.ordering,
      });
      downloadCsv(rows);
    } catch (error) {
      setExportError(error instanceof Error ? error.message : "The employee directory could not be exported.");
    } finally {
      setExporting(false);
    }
  }

  async function markNotificationRead(notificationId: string) {
    setNotificationError(null);
    setMarkingNotification(notificationId);
    try {
      await apiRequest(`/api/v1/employee-notifications/${encodeURIComponent(notificationId)}/read/`, {
        method: "POST",
      });
      await queryClient.invalidateQueries({ queryKey: ["employee-contract-notifications"] });
    } catch (error) {
      setNotificationError(error instanceof Error ? error.message : "The notification could not be updated.");
    } finally {
      setMarkingNotification(null);
    }
  }

  return (
    <section className="employee-page">
      <div className="page-heading employee-page-heading">
        <div>
          <div className="eyebrow">PEOPLE OPERATIONS</div>
          <h1>Employee directory</h1>
          <p className="page-subtitle">Find, review, and manage people in your organization.</p>
        </div>
        <div className="employee-heading-actions">
          <button type="button" className="employee-secondary-button" onClick={() => void exportDirectory()} disabled={exporting}>
            <Download size={15} /> {exporting ? "Preparing export…" : "Export CSV"}
          </button>
          {canCreate && (
            <Link to="/employees/new" className="employee-primary-button">
              <Plus size={16} /> Add employee
            </Link>
          )}
        </div>
      </div>

      <div className="employee-directory-toolbar">
        <form className="employee-search" onSubmit={applyFilters}>
          <Search size={16} aria-hidden="true" />
          <input
            aria-label="Search employees"
            placeholder={`Search name, employee ID, department${canReadContact ? ", email" : ""}…`}
            value={draft.search ?? ""}
            onChange={(event) => setDraft({ ...draft, search: event.target.value })}
          />
          <button type="submit" className="sr-only">Search</button>
        </form>
        <button
          type="button"
          className={`employee-secondary-button ${showFilters ? "is-selected" : ""}`}
          aria-expanded={showFilters}
          onClick={() => setShowFilters((visible) => !visible)}
        >
          <Filter size={15} /> Filters
        </button>
      </div>

      {showFilters && (
        <form className="employee-filter-panel" onSubmit={applyFilters}>
          <label>
            Department
            <select
              value={draft.department ?? ""}
              onChange={(event) => setDraft({ ...draft, department: event.target.value })}
            >
              <option value="">All departments</option>
              {departmentQuery.data?.map((department) => (
                <option key={department.id} value={department.id}>{department.name}</option>
              ))}
            </select>
          </label>
          <label>
            Employment status
            <select value={draft.status ?? ""} onChange={(event) => setDraft({ ...draft, status: event.target.value })}>
              <option value="">All statuses</option>
              {STATUSES.map((status) => <option key={status.value} value={status.value}>{status.label}</option>)}
            </select>
          </label>
          <label>
            Employment type
            <select
              value={draft.employment_type ?? ""}
              onChange={(event) => setDraft({ ...draft, employment_type: event.target.value })}
            >
              <option value="">All types</option>
              {EMPLOYMENT_TYPES.map((type) => <option key={type.value} value={type.value}>{type.label}</option>)}
            </select>
          </label>
          <label>
            Joined from
            <input
              type="date"
              value={draft.hire_date_from ?? ""}
              onChange={(event) => setDraft({ ...draft, hire_date_from: event.target.value })}
            />
          </label>
          <label>
            Joined through
            <input
              type="date"
              value={draft.hire_date_to ?? ""}
              onChange={(event) => setDraft({ ...draft, hire_date_to: event.target.value })}
            />
          </label>
          <div className="employee-filter-actions">
            <button type="button" className="employee-text-button" onClick={clearFilters}><X size={14} /> Clear</button>
            <button type="submit" className="employee-primary-button">Apply filters</button>
          </div>
        </form>
      )}

      {canSeeContracts && (
        <section className="employee-alert-panel" aria-labelledby="contract-alerts-heading">
          <div className="employee-table-heading">
            <div className="employee-table-heading-title">
              <span className="employee-table-icon"><Bell size={16} /></span>
              <div><h2 id="contract-alerts-heading">Contract expiry alerts</h2><p>Generated by the scheduled contract-expiry check</p></div>
            </div>
            <span className="employee-count">{notificationQuery.data?.filter((item) => !item.read_at).length ?? 0} unread</span>
          </div>
          {notificationError && <p className="employee-alert employee-alert-error" role="alert">{notificationError}</p>}
          {notificationQuery.isError ? (
            <p className="employee-alert employee-alert-error" role="alert">{notificationQuery.error.message}</p>
          ) : notificationQuery.isPending ? (
            <p className="employee-state compact" role="status">Loading expiry alerts…</p>
          ) : notificationQuery.data.length === 0 ? (
            <p className="employee-state compact">No contract expiry alerts have been generated.</p>
          ) : (
            <div className="contract-alert-list">
              {notificationQuery.data.slice(0, 5).map((notification) => (
                <article className={`contract-alert-row ${notification.read_at ? "is-read" : ""}`} key={notification.id}>
                  <div>
                    <Link to={`/employees/${notification.employee_id}`}><strong>{notification.employee_name}</strong></Link>
                    <span>{notification.employee_number} · Contract expires {new Date(`${notification.expected_end_date}T00:00:00`).toLocaleDateString()}</span>
                  </div>
                  <span className="contract-alert-days">{notification.days_before} days</span>
                  {!notification.read_at && (
                    <button
                      type="button"
                      className="employee-text-button"
                      disabled={markingNotification === notification.id}
                      onClick={() => void markNotificationRead(notification.id)}
                    >{markingNotification === notification.id ? "Saving…" : "Mark read"}</button>
                  )}
                </article>
              ))}
            </div>
          )}
        </section>
      )}

      {exportError && <p className="employee-alert employee-alert-error" role="alert">{exportError}</p>}
      {departmentQuery.isError && <p className="employee-alert employee-alert-error" role="alert">Departments could not be loaded: {departmentQuery.error.message}</p>}
      {employeeQuery.isError && <p className="employee-alert employee-alert-error" role="alert">Employees could not be loaded: {employeeQuery.error.message}</p>}

      <div className="employee-table-card">
        <div className="employee-table-heading">
          <div className="employee-table-heading-title">
            <span className="employee-table-icon"><Users size={16} /></span>
            <div><h2>All employees</h2><p>Organization employee records</p></div>
          </div>
          <span className="employee-count">{employeeQuery.data?.count ?? 0} records</span>
        </div>
        {employeeQuery.isPending ? (
          <div className="employee-state" role="status">Loading employee directory…</div>
        ) : employeeQuery.isError ? null : employeeQuery.data.results.length === 0 ? (
          <div className="employee-state">
            <strong>No employees match these filters</strong>
            <span>Try changing your search or clearing the filters.</span>
            <button type="button" className="employee-text-button" onClick={clearFilters}>Clear filters</button>
          </div>
        ) : (
          <>
            <div className="employee-table-scroll">
              <table className="employee-table">
                <thead>
                  <tr>
                    <th><button type="button" onClick={() => toggleSort("last_name")}>Employee <span aria-hidden="true">↕</span></button></th>
                    <th>Department / job title</th>
                    <th>Contact</th>
                    <th>Employment type</th>
                    <th><button type="button" onClick={() => toggleSort("hire_date")}>Joining date <span aria-hidden="true">↕</span></button></th>
                    <th>Status</th>
                    <th><span className="sr-only">View profile</span></th>
                  </tr>
                </thead>
                <tbody>
                  {employeeQuery.data.results.map((employee) => (
                    <tr key={employee.id}>
                      <td>
                        <Link className="employee-person-cell" to={`/employees/${employee.id}`}>
                          <EmployeeAvatar name={employee.full_name} photoUrl={employee.profile_photo_url} />
                          <span><strong>{employee.full_name}</strong><small>{employee.employee_number}</small></span>
                        </Link>
                      </td>
                      <td><strong>{employee.department ?? "Unassigned"}</strong><small className="employee-subline">{employee.position ?? "No position"}</small></td>
                      <td><span>{employee.email ?? "—"}</span><small className="employee-subline">{employee.phone ?? "—"}</small></td>
                      <td>{employmentLabel(employee.employment_type)}</td>
                      <td>{new Date(`${employee.hire_date}T00:00:00`).toLocaleDateString()}</td>
                      <td><span className={`employee-status-badge status-${employee.status}`}>{statusLabel(employee.status)}</span></td>
                      <td><Link className="employee-view-link" to={`/employees/${employee.id}`}>View</Link></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="employee-pagination">
              <span>
                Showing {Math.min(((filters.page ?? 1) - 1) * 25 + 1, employeeQuery.data.count)}–
                {Math.min((filters.page ?? 1) * 25, employeeQuery.data.count)} of {employeeQuery.data.count}
              </span>
              <div>
                <button
                  type="button"
                  disabled={!employeeQuery.data.previous}
                  onClick={() => setFilters({ ...filters, page: Math.max(1, (filters.page ?? 1) - 1) })}
                >Previous</button>
                <span>Page {filters.page ?? 1}</span>
                <button
                  type="button"
                  disabled={!employeeQuery.data.next}
                  onClick={() => setFilters({ ...filters, page: (filters.page ?? 1) + 1 })}
                >Next</button>
              </div>
            </div>
          </>
        )}
      </div>
    </section>
  );
}
