import { useQuery, useQueryClient, useQueries } from "@tanstack/react-query";
import { Building2, GitBranch, Layers3, MapPin, Network, Plus, Save, Search, Users, X } from "lucide-react";
import { useMemo, useState, type FormEvent } from "react";
import { useAuth } from "../auth/AuthContext";
import { isRecordValue } from "../../lib/apiClient";

type Section = "profile" | "departments" | "positions" | "branches" | "grades" | "locations" | "chart";
type ResourceSection = Exclude<Section, "profile" | "chart">;
type Row = Record<string, unknown> & { id: string };
type Choice = { value: string; label: string };
type Field = { key: string; label: string; type?: "select" | "textarea" | "number" | "url" | "email"; choices?: Choice[]; wide?: boolean };

const activeChoices = [
  { value: "active", label: "Active" },
  { value: "inactive", label: "Inactive" },
];

const resourceSections: ResourceSection[] = ["departments", "positions", "branches", "grades", "locations"];
const sections: Array<{ id: Section; label: string; icon: typeof Building2 }> = [
  { id: "profile", label: "Organization profile", icon: Building2 },
  { id: "departments", label: "Departments", icon: Users },
  { id: "positions", label: "Positions", icon: Layers3 },
  { id: "branches", label: "Branches", icon: GitBranch },
  { id: "grades", label: "Job grades", icon: Layers3 },
  { id: "locations", label: "Work locations", icon: MapPin },
  { id: "chart", label: "Organization chart", icon: Network },
];

const resourceConfig: Record<ResourceSection, { endpoint: string; title: string; label: string; columns: string[]; fields: Field[] }> = {
  departments: {
    endpoint: "departments", title: "Departments", label: "department",
    columns: ["name", "code", "manager_name", "employee_count", "status"],
    fields: [
      { key: "name", label: "Department name" }, { key: "code", label: "Department code" },
      { key: "parent", label: "Parent department", type: "select" },
      { key: "manager", label: "Department manager", type: "select" },
      { key: "description", label: "Description", type: "textarea", wide: true },
      { key: "status", label: "Status", type: "select", choices: activeChoices },
    ],
  },
  positions: {
    endpoint: "positions", title: "Positions", label: "position",
    columns: ["title", "code", "department", "grade", "status"],
    fields: [
      { key: "title", label: "Position title" }, { key: "code", label: "Position code" },
      { key: "department", label: "Department", type: "select" }, { key: "grade", label: "Employment grade", type: "select" },
      { key: "reporting_position", label: "Reports to position", type: "select" },
      { key: "description", label: "Job description", type: "textarea", wide: true },
      { key: "required_qualifications", label: "Required qualifications", type: "textarea", wide: true },
      { key: "responsibilities", label: "Responsibilities", type: "textarea", wide: true },
      { key: "status", label: "Status", type: "select", choices: activeChoices },
    ],
  },
  branches: {
    endpoint: "branches", title: "Branches", label: "branch",
    columns: ["name", "code", "manager_name", "phone", "status"],
    fields: [
      { key: "name", label: "Branch name" }, { key: "code", label: "Branch code" },
      { key: "address", label: "Address", type: "textarea", wide: true },
      { key: "email", label: "Contact email", type: "email" }, { key: "phone", label: "Phone" },
      { key: "manager", label: "Branch manager", type: "select" },
      { key: "status", label: "Status", type: "select", choices: activeChoices },
    ],
  },
  grades: {
    endpoint: "job-grades", title: "Job grades", label: "job grade",
    columns: ["code", "name", "minimum_salary", "maximum_salary", "status"],
    fields: [
      { key: "code", label: "Grade code" }, { key: "name", label: "Grade name" },
      { key: "minimum_salary", label: "Minimum salary reference", type: "number" },
      { key: "maximum_salary", label: "Maximum salary reference", type: "number" },
      { key: "description", label: "Description", type: "textarea", wide: true },
      { key: "status", label: "Status", type: "select", choices: activeChoices },
    ],
  },
  locations: {
    endpoint: "work-locations", title: "Work locations", label: "work location",
    columns: ["name", "kind", "branch", "address", "status"],
    fields: [
      { key: "name", label: "Location name" },
      { key: "kind", label: "Location type", type: "select", choices: [
        { value: "office", label: "Office" }, { value: "branch", label: "Branch" },
        { value: "remote", label: "Remote" }, { value: "hybrid", label: "Hybrid" },
      ] },
      { key: "branch", label: "Branch", type: "select" },
      { key: "address", label: "Address", type: "textarea", wide: true },
      { key: "status", label: "Status", type: "select", choices: activeChoices },
    ],
  },
};

const profileFields: Field[] = [
  { key: "name", label: "Organization name" }, { key: "logo", label: "Logo URL", type: "url" },
  { key: "registration_number", label: "Registration number" },
  { key: "tax_identification_number", label: "Tax Identification Number" },
  { key: "email", label: "Organization email", type: "email" }, { key: "phone", label: "Phone number" },
  { key: "address", label: "Physical address", type: "textarea", wide: true },
  { key: "website", label: "Website", type: "url" }, { key: "country", label: "Country" },
  { key: "timezone", label: "Time zone" }, { key: "currency", label: "Currency (ISO code)" },
  { key: "status", label: "Organization status", type: "select", choices: [
    { value: "active", label: "Active" }, { value: "suspended", label: "Suspended" }, { value: "archived", label: "Archived" },
  ] },
];

function isRow(value: unknown): value is Row {
  return isRecordValue(value) && typeof value.id === "string";
}

function display(value: unknown) {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "boolean" || typeof value === "number" || typeof value === "string") return String(value);
  return "—";
}

async function fetchRows(apiRequest: ReturnType<typeof useAuth>["apiRequest"], endpoint: string, signal?: AbortSignal): Promise<Row[]> {
  const rows: Row[] = [];
  let page = 1;
  let count = 0;
  do {
    const response = await apiRequest(`/api/v1/${endpoint}/?page=${page}&page_size=100`, { signal });
    if (!isRecordValue(response) || typeof response.count !== "number" || !Array.isArray(response.results) || !response.results.every(isRow)) {
      throw new Error(`The ${endpoint} service returned an invalid response.`);
    }
    rows.push(...response.results);
    count = response.count;
    page += 1;
  } while (rows.length < count);
  return rows;
}

function toFormValues(row: Row | null): Record<string, string> {
  if (!row) return {};
  const values: Record<string, string> = {};
  for (const [key, value] of Object.entries(row)) {
    if (typeof value === "string" || typeof value === "number") values[key] = String(value);
    else if (value === null) values[key] = "";
  }
  return values;
}

export function OrganizationPage() {
  const { apiRequest, session } = useAuth();
  const queryClient = useQueryClient();
  const [section, setSection] = useState<Section>("profile");
  const [editing, setEditing] = useState<Row | null>(null);
  const [viewingDepartment, setViewingDepartment] = useState<Row | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [profileDraft, setProfileDraft] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [search, setSearch] = useState("");
  const [chartDepartment, setChartDepartment] = useState("");

  const canManage = session?.user.roles.some((role) =>
    ["Super Administrator", "HR Administrator", "HR Officer"].includes(role),
  ) ?? false;
  const canManageProfile = session?.user.roles.some((role) =>
    ["Super Administrator", "HR Administrator"].includes(role),
  ) ?? false;

  const profileQuery = useQuery({
    queryKey: ["organization-profile"],
    queryFn: async ({ signal }) => {
      const result = await apiRequest("/api/v1/organization/", { signal });
      if (!isRecordValue(result)) throw new Error("The organization service returned an invalid profile.");
      return result;
    },
  });
  const resourceQueries = useQueries({
    queries: resourceSections.map((resource) => ({
      queryKey: ["organization-resource", resource],
      queryFn: ({ signal }: { signal: AbortSignal }) => fetchRows(apiRequest, resourceConfig[resource].endpoint, signal),
    })),
  });
  const chartQuery = useQuery({
    queryKey: ["organization-chart"],
    queryFn: async ({ signal }) => {
      const result = await apiRequest("/api/v1/organization-chart/", { signal });
      if (!isRecordValue(result) || !Array.isArray(result.departments) || !Array.isArray(result.employees)) {
        throw new Error("The organization chart service returned an invalid response.");
      }
      return result;
    },
  });

  const resources: Partial<Record<ResourceSection, Row[]>> = {};
  resourceSections.forEach((resource, index) => {
    resources[resource] = resourceQueries[index]?.data ?? [];
  });
  const activeResource = resourceSections.includes(section as ResourceSection) ? section as ResourceSection : null;
  const activeConfig = activeResource ? resourceConfig[activeResource] : null;
  const activeRows = activeResource ? resources[activeResource] ?? [] : [];
  const organizationFields = profileFields.filter((field) => profileQuery.data && field.key in profileQuery.data);
  const canReadSalaryReference = session?.user.roles.some((role) =>
    ["Super Administrator", "HR Administrator"].includes(role),
  ) ?? false;

  const chartDepartments = useMemo(() => {
    const rows = chartQuery.data?.departments;
    return Array.isArray(rows) ? rows.filter(isRecordValue) : [];
  }, [chartQuery.data]);
  const chartEmployees = useMemo(() => {
    const rows = chartQuery.data?.employees;
    return Array.isArray(rows) ? rows.filter(isRecordValue) : [];
  }, [chartQuery.data]);

  function selectSection(next: Section) {
    setSection(next);
    setEditing(null);
    setViewingDepartment(null);
    setDraft({});
    setNotice(null);
    setError(null);
  }

  function startCreate() {
    setEditing(null);
    setViewingDepartment(null);
    setDraft({});
    setNotice(null);
    setError(null);
  }

  function startEdit(row: Row) {
    setEditing(row);
    setViewingDepartment(null);
    setDraft(toFormValues(row));
    setNotice(null);
    setError(null);
  }

  function viewDepartment(row: Row) {
    setViewingDepartment(row);
    setEditing(null);
    setDraft({ __closed: "true" });
    setNotice(null);
    setError(null);
  }

  function choicesFor(field: Field): Choice[] {
    if (field.choices) return field.choices;
    if (field.key === "department" || field.key === "parent") {
      return (resources.departments ?? []).map((item) => ({
        value: item.id,
        label: `${display(item.name)} (${display(item.code)})`,
      }));
    }
    if (field.key === "grade") {
      return (resources.grades ?? []).map((item) => ({ value: item.id, label: `${display(item.code)} · ${display(item.name)}` }));
    }
    if (field.key === "reporting_position") {
      return (resources.positions ?? []).filter((item) => item.id !== editing?.id)
        .map((item) => ({ value: item.id, label: `${display(item.title)} (${display(item.code)})` }));
    }
    if (field.key === "branch") {
      return (resources.branches ?? []).map((item) => ({ value: item.id, label: `${display(item.name)} (${display(item.code)})` }));
    }
    if (field.key === "manager") {
      return chartEmployees.map((item) => ({ value: String(item.id ?? ""), label: String(item.name ?? "") }))
        .filter((item) => item.value && item.label);
    }
    return [];
  }

  async function saveResource(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!activeResource || !activeConfig) return;
    setError(null);
    setNotice(null);
    setSaving(true);
    try {
      const body: Record<string, string> = {};
      for (const field of activeConfig.fields) {
        if (field.key in draft) body[field.key] = draft[field.key];
      }
      await apiRequest(
        `/api/v1/${activeConfig.endpoint}/${editing ? `${encodeURIComponent(editing.id)}/` : ""}`,
        { method: editing ? "PATCH" : "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) },
      );
      await queryClient.invalidateQueries({ queryKey: ["organization-resource"] });
      await queryClient.invalidateQueries({ queryKey: ["organization-chart"] });
      setEditing(null);
      setDraft({});
      setNotice(`${activeConfig.label} ${editing ? "updated" : "created"} successfully.`);
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : `The ${activeConfig.label} could not be saved.`);
    } finally {
      setSaving(false);
    }
  }

  async function saveProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setNotice(null);
    setSaving(true);
    try {
      const body: Record<string, string> = {};
      for (const field of organizationFields) {
        if (field.key in profileDraft) body[field.key] = profileDraft[field.key];
      }
      await apiRequest("/api/v1/organization/", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      await queryClient.invalidateQueries({ queryKey: ["organization-profile"] });
      setProfileDraft({});
      setNotice("Organization profile saved.");
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "The organization profile could not be saved.");
    } finally {
      setSaving(false);
    }
  }

  const filteredChartDepartments = chartDepartments.filter((item) => {
    const matchesDepartment = !chartDepartment || item.id === chartDepartment;
    const departmentId = String(item.id ?? "");
    const positions = Array.isArray(item.positions) ? item.positions : [];
    const people = chartEmployees.filter((employee) => employee.department_id === departmentId);
    const searchable = [
      item.name,
      item.code,
      item.manager,
      item.parent_id,
      ...positions.flatMap((position) => isRecordValue(position) ? [position.title, position.reports_to] : []),
      ...people.flatMap((employee) => [employee.name, employee.position, employee.manager]),
    ].map((value) => String(value ?? "")).join(" ").toLowerCase();
    return matchesDepartment && searchable.includes(search.toLowerCase());
  });
  const statCards: Array<{ label: string; count: number }> = [
    { label: "Departments", count: resources.departments?.length ?? 0 },
    { label: "Positions", count: resources.positions?.length ?? 0 },
    { label: "Branches", count: resources.branches?.length ?? 0 },
    { label: "Work locations", count: resources.locations?.length ?? 0 },
  ];

  function displayCell(row: Row, key: string) {
    const raw = row[key];
    if (typeof raw === "string") {
      const related: Array<[ResourceSection, string]> = [
        ["departments", "parent"], ["departments", "department"],
        ["grades", "grade"], ["branches", "branch"],
        ["positions", "reporting_position"],
      ];
      for (const [resource, field] of related) {
        if (field === key) {
          const found = (resources[resource] ?? []).find((item) => item.id === raw);
          if (found) return String(found.name ?? found.title ?? found.code ?? raw);
        }
      }
    }
    return display(raw);
  }

  return (
    <section className="organization-page">
      <div className="page-heading">
        <div>
          <div className="eyebrow">ORGANIZATION ADMINISTRATION</div>
          <h1>Organization</h1>
          <p className="page-subtitle">Manage the structure, locations, and reporting relationships for your workspace.</p>
        </div>
        {activeConfig && canManage && (
          <button type="button" className="employee-primary-button" onClick={startCreate}>
            <Plus size={16} /> Add {activeConfig.label}
          </button>
        )}
      </div>

      <nav className="organization-tabs" aria-label="Organization sections">
        {sections.map(({ id, label, icon: Icon }) => (
          <button key={id} type="button" className={section === id ? "organization-tab is-active" : "organization-tab"}
            aria-current={section === id ? "page" : undefined} onClick={() => selectSection(id)}>
            <Icon size={15} />{label}
          </button>
        ))}
      </nav>

      {(error || profileQuery.isError || resourceQueries.some((query) => query.isError) || chartQuery.isError) && (
        <p className="employee-alert employee-alert-error" role="alert">
          {error ?? profileQuery.error?.message ?? resourceQueries.find((query) => query.isError)?.error?.message ?? chartQuery.error?.message}
        </p>
      )}
      {notice && <p className="employee-alert employee-alert-success" role="status">{notice}</p>}

      {section === "profile" && (
        <div className="organization-profile-layout">
          <section className="employee-form-card">
            <div className="employee-form-card-heading">
              <span className="employee-table-icon"><Building2 size={16} /></span>
              <div><h2>Organization profile</h2><p>Legal, contact, and regional settings</p></div>
            </div>
            {profileQuery.isPending ? <div className="employee-state compact">Loading organization profile…</div> : profileQuery.data !== undefined ? (
              <form className="organization-form" onSubmit={(event) => void saveProfile(event)}>
                {typeof profileQuery.data.logo === "string" && profileQuery.data.logo && (
                  <img className="organization-logo-preview" src={profileQuery.data.logo} alt={`${String(profileQuery.data.name ?? "Organization")} logo`} />
                )}
                <div className="organization-fields">
                  {organizationFields.map((field) => (
                    <label className={field.wide ? "organization-field is-wide" : "organization-field"} key={field.key}>
                      {field.label}
                      {field.type === "select" ? (
                        <select disabled={!canManageProfile} value={profileDraft[field.key] ?? String(profileQuery.data[field.key] ?? "")}
                          onChange={(event) => setProfileDraft({ ...profileDraft, [field.key]: event.target.value })}>
                          {field.choices?.map((choice) => <option key={choice.value} value={choice.value}>{choice.label}</option>)}
                        </select>
                      ) : field.type === "textarea" ? (
                        <textarea disabled={!canManageProfile} value={profileDraft[field.key] ?? String(profileQuery.data[field.key] ?? "")}
                          onChange={(event) => setProfileDraft({ ...profileDraft, [field.key]: event.target.value })} />
                      ) : (
                        <input disabled={!canManageProfile} type={field.type ?? "text"} value={profileDraft[field.key] ?? String(profileQuery.data[field.key] ?? "")}
                          onChange={(event) => setProfileDraft({ ...profileDraft, [field.key]: event.target.value })} />
                      )}
                    </label>
                  ))}
                </div>
                {canManageProfile && <div className="organization-form-actions">
                  <button className="employee-primary-button" type="submit" disabled={saving}><Save size={15} />{saving ? "Saving…" : "Save profile"}</button>
                </div>}
              </form>
            ) : null}
          </section>
          <aside className="organization-stat-grid">
            {statCards.map(({ label, count }) => <div className="organization-stat" key={label}>
              <span>{label}</span><strong>{count}</strong>
            </div>)}
          </aside>
        </div>
      )}

      {activeConfig && activeResource && (
        <div className="organization-resource-layout">
          <section className="employee-table-card">
            <div className="employee-table-heading">
              <div className="employee-table-heading-title"><span className="employee-table-icon"><Users size={16} /></span>
                <div><h2>{activeConfig.title}</h2><p>Organization-wide directory</p></div></div>
              <span className="employee-count">{activeRows.length} records</span>
            </div>
            {resourceQueries[resourceSections.indexOf(activeResource)]?.isPending ? <div className="employee-state">Loading {activeConfig.title.toLowerCase()}…</div> :
              activeRows.length === 0 ? <div className="employee-state"><strong>No {activeConfig.title.toLowerCase()} yet</strong>
                {canManage && <button className="employee-text-button" type="button" onClick={startCreate}>Create the first {activeConfig.label}</button>}</div> :
                <div className="employee-table-scroll"><table className="employee-table">
                  <thead><tr>
                    {activeConfig.columns.filter((key) => canReadSalaryReference || !["minimum_salary", "maximum_salary"].includes(key)).map((key) => <th key={key}>{key.replaceAll("_", " ")}</th>)}
                    {(canManage || activeResource === "departments") && <th>Action</th>}
                  </tr></thead>
                  <tbody>{activeRows.map((row) => <tr key={row.id}>
                    {activeConfig.columns.filter((key) => canReadSalaryReference || !["minimum_salary", "maximum_salary"].includes(key)).map((key) => <td key={key}>
                      {key === "status" ? <span className={`employee-status-badge status-${String(row[key] ?? "")}`}>{displayCell(row, key)}</span> : displayCell(row, key)}
                    </td>)}
                    {(canManage || activeResource === "departments") && <td className="organization-row-actions">
                      {activeResource === "departments" && <button className="employee-view-link" type="button" onClick={() => viewDepartment(row)}>Details</button>}
                      {canManage && <button className="employee-view-link" type="button" onClick={() => startEdit(row)}>Edit</button>}
                    </td>}
                  </tr>)}</tbody>
                </table></div>}
          </section>
          {activeResource === "departments" && viewingDepartment && (
            <section className="employee-form-card organization-editor">
              <div className="employee-form-card-heading">
                <div><h2>{String(viewingDepartment.name ?? "Department")}</h2><p>Department details</p></div>
                <button className="icon-button" type="button" aria-label="Close department details" onClick={() => setViewingDepartment(null)}><X size={16} /></button>
              </div>
              <dl className="organization-department-details">
                <div><dt>Code</dt><dd>{String(viewingDepartment.code ?? "—")}</dd></div>
                <div><dt>Status</dt><dd>{String(viewingDepartment.status ?? "—")}</dd></div>
                <div><dt>Manager</dt><dd>{String(viewingDepartment.manager_name ?? "Unassigned")}</dd></div>
                <div><dt>Parent department</dt><dd>{displayCell(viewingDepartment, "parent")}</dd></div>
                <div><dt>Employees</dt><dd>{String(viewingDepartment.employee_count ?? 0)}</dd></div>
                <div className="is-wide"><dt>Description</dt><dd>{String(viewingDepartment.description ?? "No description provided.")}</dd></div>
              </dl>
              <h3 className="organization-related-heading">Positions in this department</h3>
              {(resources.positions ?? []).filter((position) => position.department === viewingDepartment.id).length === 0 ? (
                <p className="organization-no-related">No positions are assigned to this department.</p>
              ) : (
                <div className="organization-related-list">
                  {(resources.positions ?? []).filter((position) => position.department === viewingDepartment.id).map((position) =>
                    <article key={position.id}><strong>{String(position.title ?? "")}</strong><span>{String(position.code ?? "")} · {String(position.status ?? "")}</span></article>,
                  )}
                </div>
              )}
            </section>
          )}
          {canManage && (editing !== null || Object.keys(draft).length === 0) && (
            <section className="employee-form-card organization-editor">
              <div className="employee-form-card-heading">
                <div><h2>{editing ? `Edit ${activeConfig.label}` : `New ${activeConfig.label}`}</h2>
                  <p>{editing ? "Update details and save changes." : "Create a record for this organization."}</p></div>
                <button className="icon-button" type="button" aria-label="Close form" onClick={() => { setEditing(null); setDraft({ __closed: "true" }); }}><X size={16} /></button>
              </div>
              <form className="organization-form" onSubmit={(event) => void saveResource(event)}>
                <div className="organization-fields">
                  {activeConfig.fields.filter((field) =>
                    field.key !== "minimum_salary" && field.key !== "maximum_salary"
                      ? true
                      : session?.user.roles.some((role) => ["Super Administrator", "HR Administrator"].includes(role)),
                  ).map((field) => {
                    const value = draft[field.key] ?? "";
                    return <label className={field.wide ? "organization-field is-wide" : "organization-field"} key={field.key}>
                      {field.label}
                      {field.type === "select" ? (
                        <select value={value} onChange={(event) => setDraft({ ...draft, [field.key]: event.target.value })}>
                          <option value="">Select…</option>
                          {choicesFor(field).map((choice) => <option key={choice.value} value={choice.value}>{choice.label}</option>)}
                        </select>
                      ) : field.type === "textarea" ? (
                        <textarea value={value} onChange={(event) => setDraft({ ...draft, [field.key]: event.target.value })} />
                      ) : (
                        <input type={field.type ?? "text"} min={field.type === "number" ? "0" : undefined} step={field.type === "number" ? "0.01" : undefined}
                          value={value} onChange={(event) => setDraft({ ...draft, [field.key]: event.target.value })} />
                      )}
                    </label>;
                  })}
                </div>
                <div className="organization-form-actions">
                  <button className="employee-primary-button" type="submit" disabled={saving}><Save size={15} />{saving ? "Saving…" : "Save"}</button>
                  <button className="employee-secondary-button" type="button" onClick={() => { setEditing(null); setDraft({ __closed: "true" }); }}>Cancel</button>
                </div>
              </form>
            </section>
          )}
        </div>
      )}

      {section === "chart" && (
        <section className="employee-table-card organization-chart">
          <div className="employee-table-heading">
            <div className="employee-table-heading-title"><span className="employee-table-icon"><Network size={16} /></span>
              <div><h2>Organization chart</h2><p>Departments, leadership, positions, and reporting lines</p></div></div>
            <span className="employee-count">{chartDepartments.length} departments</span>
          </div>
          <div className="organization-chart-tools">
            <label className="employee-search"><Search size={16} /><input aria-label="Search organization chart" placeholder="Search departments or managers…" value={search} onChange={(event) => setSearch(event.target.value)} /></label>
            <select aria-label="Filter chart by department" value={chartDepartment} onChange={(event) => setChartDepartment(event.target.value)}>
              <option value="">All departments</option>
              {chartDepartments.map((department) => <option key={String(department.id)} value={String(department.id)}>{String(department.name)}</option>)}
            </select>
          </div>
          {chartQuery.isPending ? <div className="employee-state">Loading organization chart…</div> : filteredChartDepartments.length === 0 ? (
            <div className="employee-state">No departments match this chart filter.</div>
          ) : <div>
            {chartEmployees.filter((employee) => employee.manager_id === null).length > 0 && (
              <section className="organization-leadership">
                <h3>Organization leadership</h3>
                <div>{chartEmployees.filter((employee) => employee.manager_id === null).map((leader) =>
                  <article key={String(leader.id)}><strong>{String(leader.name ?? "")}</strong><span>{String(leader.position ?? "Leadership")}</span></article>,
                )}</div>
              </section>
            )}
            <div className="organization-chart-grid">
            {filteredChartDepartments.map((department) => {
              const departmentId = String(department.id ?? "");
              const employees = chartEmployees.filter((employee) => employee.department_id === departmentId);
              const departmentPositions = Array.isArray(department.positions) ? department.positions.filter(isRecordValue) : [];
              const parentDepartment = chartDepartments.find((item) => item.id === department.parent_id);
              return <article className="organization-chart-card" key={departmentId}>
                <div className="organization-chart-department">
                  <span>{String(department.code ?? "")}</span><strong>{String(department.name ?? "")}</strong>
                  <small>{String(department.employee_count ?? 0)} employees</small>
                </div>
                {parentDepartment && <div className="organization-chart-parent">Reports to {String(parentDepartment.name ?? "")}</div>}
                <div className="organization-chart-manager"><span>Department manager</span><strong>{String(department.manager ?? "Unassigned")}</strong></div>
                {departmentPositions.map((position) => <div className="organization-chart-position" key={String(position.id)}>
                  <strong>{String(position.title ?? "")}</strong>
                  {typeof position.reports_to === "string" && <small>Reports to {position.reports_to}</small>}
                </div>)}
                {employees.map((employee) => <div className="organization-chart-employee" key={String(employee.id)}>
                  <strong>{String(employee.name ?? "")}</strong>
                  <small>{String(employee.position ?? "Employee")}{employee.manager ? ` · Reports to ${String(employee.manager)}` : ""}</small>
                </div>)}
              </article>;
            })}
            </div>
          </div>}
        </section>
      )}
    </section>
  );
}
