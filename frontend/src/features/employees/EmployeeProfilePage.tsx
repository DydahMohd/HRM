import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  BriefcaseBusiness,
  CalendarDays,
  Download,
  FileText,
  History,
  ImagePlus,
  Shield,
  Trash2,
  UserRound,
} from "lucide-react";
import { useState, type ChangeEvent, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { EmployeeAvatar } from "./EmployeeAvatar";
import {
  employeePath,
  fetchEmployee,
  fetchEmployeeArray,
  type EmployeeDocument,
  type EmployeeHistory,
  type EmploymentContract,
} from "./employeesApi";
import { isRecordValue } from "../../lib/apiClient";

type ProfileTab = "overview" | "personal" | "employment" | "documents" | "contracts" | "emergency" | "history";

const TABS: Array<{ id: ProfileTab; label: string }> = [
  { id: "overview", label: "Overview" },
  { id: "personal", label: "Personal information" },
  { id: "employment", label: "Employment" },
  { id: "documents", label: "Documents" },
  { id: "contracts", label: "Contracts" },
  { id: "emergency", label: "Emergency contacts" },
  { id: "history", label: "Employment history" },
];

const STATUS_OPTIONS = [
  { value: "active", label: "Active" },
  { value: "on_leave", label: "On leave" },
  { value: "inactive", label: "Inactive" },
  { value: "suspended", label: "Suspended" },
  { value: "terminated", label: "Terminated" },
  { value: "resigned", label: "Resigned" },
  { value: "retired", label: "Retired" },
];

const DOCUMENT_TYPES = [
  { value: "contract", label: "Employment contract" },
  { value: "academic_certificate", label: "Academic certificate" },
  { value: "professional_certificate", label: "Professional certificate" },
  { value: "identification", label: "Identification document" },
  { value: "appointment_letter", label: "Appointment letter" },
  { value: "other", label: "Other" },
];

function isDocument(value: unknown): value is EmployeeDocument {
  return (
    isRecordValue(value) &&
    typeof value.id === "string" &&
    typeof value.document_type === "string" &&
    typeof value.name === "string" &&
    typeof value.mime_type === "string" &&
    (value.contract === null || typeof value.contract === "string") &&
    typeof value.created_at === "string" &&
    (value.download_url === null || typeof value.download_url === "string")
  );
}

function isContract(value: unknown): value is EmploymentContract {
  return (
    isRecordValue(value) &&
    typeof value.id === "string" &&
    typeof value.employee === "string" &&
    typeof value.employee_name === "string" &&
    typeof value.contract_type === "string" &&
    typeof value.status === "string" &&
    typeof value.start_date === "string" &&
    (value.end_date === null || typeof value.end_date === "string") &&
    (value.renewed_from === null || typeof value.renewed_from === "string")
  );
}

function isHistory(value: unknown): value is EmployeeHistory {
  return (
    isRecordValue(value) &&
    typeof value.id === "string" &&
    typeof value.event_type === "string" &&
    typeof value.effective_date === "string" &&
    typeof value.actor_name === "string" &&
    typeof value.created_at === "string"
  );
}

function displayDate(value?: string | null) {
  return value ? new Date(`${value.slice(0, 10)}T00:00:00`).toLocaleDateString() : "—";
}

function labelFor(value: string) {
  return value
    .split("_")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

export function EmployeeProfilePage() {
  const { id = "" } = useParams();
  const { apiRequest, apiFileRequest, session } = useAuth();
  const queryClient = useQueryClient();
  const [activeTab, setActiveTab] = useState<ProfileTab>("overview");
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);
  const [savingStatus, setSavingStatus] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [downloading, setDownloading] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const [effectiveDate, setEffectiveDate] = useState(new Date().toISOString().slice(0, 10));
  const [statusReason, setStatusReason] = useState("");
  const [documentType, setDocumentType] = useState("other");
  const [documentContract, setDocumentContract] = useState("");
  const [contractType, setContractType] = useState("fixed_term");
  const [contractStart, setContractStart] = useState("");
  const [contractEnd, setContractEnd] = useState("");
  const [renewingContract, setRenewingContract] = useState<EmploymentContract | null>(null);

  const employeeQuery = useQuery({
    queryKey: ["employee", id],
    queryFn: ({ signal }) => fetchEmployee(apiRequest, id, signal),
    enabled: Boolean(id),
  });
  const documentsQuery = useQuery({
    queryKey: ["employee-documents", id],
    queryFn: ({ signal }) => fetchEmployeeArray(apiRequest, `${employeePath(id)}/documents/`, isDocument, signal),
    enabled: Boolean(id) && activeTab === "documents",
  });
  const contractsQuery = useQuery({
    queryKey: ["employee-contracts", id],
    queryFn: ({ signal }) => fetchEmployeeArray(apiRequest, `${employeePath(id)}/contracts/`, isContract, signal),
    enabled: Boolean(id) && (activeTab === "contracts" || activeTab === "documents"),
  });
  const historyQuery = useQuery({
    queryKey: ["employee-history", id],
    queryFn: ({ signal }) => fetchEmployeeArray(apiRequest, `${employeePath(id)}/history/`, isHistory, signal),
    enabled: Boolean(id) && activeTab === "history",
  });

  const roles = session?.user.roles ?? [];
  const canManage = roles.some((role) => ["Super Administrator", "HR Administrator", "HR Officer"].includes(role));
  const canManageCompensation = roles.some((role) => ["Super Administrator", "HR Administrator"].includes(role));
  const canViewSensitive = roles.some((role) => ["Super Administrator", "HR Administrator", "HR Officer"].includes(role));
  const canViewDocuments = canManage || roles.includes("Employee");
  const canViewContracts = canManage || roles.includes("Department Manager") || roles.includes("Employee");
  const visibleTabs = TABS.filter((tab) => {
    if (tab.id === "personal" || tab.id === "emergency") return canViewSensitive;
    if (tab.id === "documents") return canViewDocuments;
    if (tab.id === "contracts") return canViewContracts;
    if (tab.id === "history") return canViewSensitive || roles.includes("Department Manager") || roles.includes("Employee");
    return true;
  });
  const employee = employeeQuery.data;

  async function uploadPhoto(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    setError(null);
    setSuccess(null);
    setUploading(true);
    try {
      const form = new FormData();
      form.append("file", file);
      await apiRequest(`${employeePath(id)}/photo/`, { method: "POST", body: form });
      await queryClient.invalidateQueries({ queryKey: ["employee", id] });
      await queryClient.invalidateQueries({ queryKey: ["employees"] });
      setSuccess("Profile photo updated.");
    } catch (uploadError) {
      setError(uploadError instanceof Error ? uploadError.message : "The profile photo could not be uploaded.");
    } finally {
      setUploading(false);
      event.target.value = "";
    }
  }

  async function uploadDocument(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formElement = event.currentTarget;
    const fileInput = formElement.elements.namedItem("document-file");
    if (!(fileInput instanceof HTMLInputElement) || !fileInput.files?.[0]) {
      setError("Choose a PDF or image document to upload.");
      return;
    }
    const form = new FormData();
    form.append("file", fileInput.files[0]);
    form.append("document_type", documentType);
    form.append("name", fileInput.files[0].name);
    if (documentContract) form.append("contract", documentContract);
    setError(null);
    setSuccess(null);
    setUploading(true);
    try {
      await apiRequest(`${employeePath(id)}/documents/`, { method: "POST", body: form });
      await queryClient.invalidateQueries({ queryKey: ["employee-documents", id] });
      await queryClient.invalidateQueries({ queryKey: ["employee", id] });
      formElement.reset();
      setSuccess("Employee document uploaded securely.");
      setDocumentContract("");
    } catch (uploadError) {
      setError(uploadError instanceof Error ? uploadError.message : "The document could not be uploaded.");
    } finally {
      setUploading(false);
    }
  }

  async function downloadDocument(document: EmployeeDocument) {
    if (!document.download_url) {
      setError("This legacy document record has no stored file.");
      return;
    }
    setError(null);
    setDownloading(document.id);
    try {
      const blob = await apiFileRequest(document.download_url);
      const url = URL.createObjectURL(blob);
      const link = window.document.createElement("a");
      link.href = url;
      link.download = document.name;
      link.click();
      URL.revokeObjectURL(url);
    } catch (downloadError) {
      setError(downloadError instanceof Error ? downloadError.message : "The document could not be downloaded.");
    } finally {
      setDownloading(null);
    }
  }

  async function deleteDocument(document: EmployeeDocument) {
    if (!window.confirm(`Permanently delete "${document.name}"?`)) return;
    setError(null);
    setSuccess(null);
    try {
      await apiRequest(`${employeePath(id)}/documents/${encodeURIComponent(document.id)}/`, { method: "DELETE" });
      await queryClient.invalidateQueries({ queryKey: ["employee-documents", id] });
      await queryClient.invalidateQueries({ queryKey: ["employee", id] });
      setSuccess("Document deleted.");
    } catch (deleteError) {
      setError(deleteError instanceof Error ? deleteError.message : "The document could not be deleted.");
    }
  }

  async function changeStatus(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!employee) return;
    if (!window.confirm(`Change ${employee.full_name}'s status to ${labelFor(status)}?`)) return;
    setError(null);
    setSuccess(null);
    setSavingStatus(true);
    try {
      await apiRequest(`${employeePath(id)}/status/`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status, effective_date: effectiveDate, reason: statusReason }),
      });
      await queryClient.invalidateQueries({ queryKey: ["employee", id] });
      await queryClient.invalidateQueries({ queryKey: ["employees"] });
      await queryClient.invalidateQueries({ queryKey: ["employee-history", id] });
      setSuccess("Employment status and history were updated.");
      setStatusReason("");
    } catch (statusError) {
      setError(statusError instanceof Error ? statusError.message : "The status could not be updated.");
    } finally {
      setSavingStatus(false);
    }
  }

  async function createContract(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const formElement = event.currentTarget;
    setError(null);
    setSuccess(null);
    const formData = new FormData(event.currentTarget);
    const payload = {
      contract_type: contractType,
      status: String(formData.get("contract-status") ?? "active"),
      start_date: contractStart,
      end_date: contractEnd || null,
    };
    try {
      await apiRequest(`${employeePath(id)}/contracts/`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      await queryClient.invalidateQueries({ queryKey: ["employee-contracts", id] });
      await queryClient.invalidateQueries({ queryKey: ["employee", id] });
      await queryClient.invalidateQueries({ queryKey: ["employee-history", id] });
      setSuccess("Employment contract created.");
      setContractStart("");
      setContractEnd("");
      formElement.reset();
    } catch (contractError) {
      setError(contractError instanceof Error ? contractError.message : "The contract could not be created.");
    }
  }

  async function renewContract(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!renewingContract) return;
    setError(null);
    setSuccess(null);
    const formData = new FormData(event.currentTarget);
    const payload = {
      contract_type: contractType,
      start_date: contractStart,
      end_date: contractEnd || null,
      reason: String(formData.get("renewal-reason") ?? "Contract renewal"),
    };
    try {
      await apiRequest(`${employeePath(id)}/contracts/${encodeURIComponent(renewingContract.id)}/renew/`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      await queryClient.invalidateQueries({ queryKey: ["employee-contracts", id] });
      await queryClient.invalidateQueries({ queryKey: ["employee", id] });
      await queryClient.invalidateQueries({ queryKey: ["employee-history", id] });
      setSuccess("Contract renewed and the prior contract retained in history.");
      setRenewingContract(null);
      setContractStart("");
      setContractEnd("");
    } catch (renewError) {
      setError(renewError instanceof Error ? renewError.message : "The contract could not be renewed.");
    }
  }

  if (employeeQuery.isPending) return <div className="employee-state" role="status">Loading employee profile…</div>;
  if (employeeQuery.isError) return <p className="employee-alert employee-alert-error" role="alert">{employeeQuery.error.message}</p>;
  if (!employee) return <p className="employee-alert employee-alert-error" role="alert">Employee profile was not found.</p>;

  const primaryAddress = employee.addresses?.find((address) => address.is_primary) ?? employee.addresses?.[0];
  const canEdit = canManage;

  return (
    <section className="employee-page">
      <Link to="/employees" className="employee-back-link"><ArrowLeft size={15} /> Employee directory</Link>
      <div className="employee-profile-header">
        <div className="employee-profile-person">
          <EmployeeAvatar name={employee.full_name} photoUrl={employee.profile_photo_url} className="employee-avatar-large" />
          <div>
            <div className="eyebrow">EMPLOYEE PROFILE</div>
            <h1>{employee.full_name}</h1>
            <p className="employee-profile-subtitle">{employee.position ?? "Position not assigned"} · {employee.department ?? "No department"}</p>
            <div className="employee-profile-meta">
              <span>{employee.employee_number}</span>
              <span className={`employee-status-badge status-${employee.status}`}>{labelFor(employee.status)}</span>
              <span>{labelFor(employee.employment_type)}</span>
            </div>
          </div>
        </div>
        <div className="employee-profile-actions">
          {canEdit && <Link className="employee-primary-button" to={`/employees/${employee.id}/edit`}>Edit employee</Link>}
          {canEdit && (
            <label className="employee-secondary-button employee-photo-button">
              <ImagePlus size={15} /> {uploading ? "Uploading…" : "Update photo"}
              <input type="file" accept=".jpg,.jpeg,.png,.webp" disabled={uploading} onChange={(event) => void uploadPhoto(event)} />
            </label>
          )}
        </div>
      </div>

      {error && <p className="employee-alert employee-alert-error" role="alert">{error}</p>}
      {success && <p className="employee-alert employee-alert-success" role="status">{success}</p>}

      <div className="employee-profile-tabs" role="tablist" aria-label="Employee profile sections">
        {visibleTabs.map((tab) => (
          <button
            type="button"
            key={tab.id}
            role="tab"
            aria-selected={activeTab === tab.id}
            className={activeTab === tab.id ? "is-active" : ""}
            onClick={() => setActiveTab(tab.id)}
          >{tab.label}</button>
        ))}
      </div>

      {activeTab === "overview" && (
        <div className="employee-profile-grid">
          <section className="employee-info-card">
            <div className="employee-card-heading"><UserRound size={17} /><div><h2>At a glance</h2><p>Core employee details</p></div></div>
            <dl className="employee-detail-list">
              <div><dt>Employee ID</dt><dd>{employee.employee_number}</dd></div>
              <div><dt>Department</dt><dd>{employee.department ?? "Unassigned"}</dd></div>
              <div><dt>Job title</dt><dd>{employee.position ?? "Unassigned"}</dd></div>
              <div><dt>Manager</dt><dd>{employee.manager ?? "—"}</dd></div>
              <div><dt>Employment type</dt><dd>{labelFor(employee.employment_type)}</dd></div>
              <div><dt>Joining date</dt><dd>{displayDate(employee.hire_date)}</dd></div>
              <div><dt>Work location</dt><dd>{employee.work_location || "—"}</dd></div>
              {canManageCompensation && employee.salary != null && <div><dt>Annual compensation</dt><dd>{Number(employee.salary).toLocaleString(undefined, { style: "currency", currency: employee.salary_currency || "USD" })}</dd></div>}
            </dl>
          </section>
          <section className="employee-info-card">
            <div className="employee-card-heading"><BriefcaseBusiness size={17} /><div><h2>Contact information</h2><p>Authorized organization contact details</p></div></div>
            <dl className="employee-detail-list">
              <div><dt>Email</dt><dd>{employee.email || "—"}</dd></div>
              <div><dt>Phone</dt><dd>{employee.phone || "—"}</dd></div>
              <div><dt>Address</dt><dd>{primaryAddress ? [primaryAddress.line_1, primaryAddress.city, primaryAddress.country_code].filter(Boolean).join(", ") : "—"}</dd></div>
            </dl>
          </section>
          {canEdit && (
            <section className="employee-info-card employee-status-form-card">
              <div className="employee-card-heading"><Shield size={17} /><div><h2>Employment status</h2><p>Status changes are dated and retained in employment history.</p></div></div>
              <form className="employee-inline-form" onSubmit={(event) => void changeStatus(event)}>
                <label>New status<select required value={status} onChange={(event) => setStatus(event.target.value)}><option value="">Select a status</option>{STATUS_OPTIONS.filter((option) => option.value !== employee.status).map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select></label>
                <label>Effective date<input type="date" required max={new Date().toISOString().slice(0, 10)} value={effectiveDate} onChange={(event) => setEffectiveDate(event.target.value)} /></label>
                <label className="employee-form-wide">Reason<textarea required maxLength={500} value={statusReason} onChange={(event) => setStatusReason(event.target.value)} placeholder="Provide the reason for this status change" /></label>
                <button className="employee-primary-button" type="submit" disabled={savingStatus}>{savingStatus ? "Saving…" : "Record status change"}</button>
              </form>
            </section>
          )}
        </div>
      )}

      {activeTab === "personal" && (
        <section className="employee-info-card">
          <div className="employee-card-heading"><UserRound size={17} /><div><h2>Personal information</h2><p>Confidential details available to authorized HR staff.</p></div></div>
          <dl className="employee-detail-list employee-detail-grid">
            <div><dt>First name</dt><dd>{employee.first_name}</dd></div>
            <div><dt>Middle name</dt><dd>{employee.middle_name || "—"}</dd></div>
            <div><dt>Last name</dt><dd>{employee.last_name}</dd></div>
            <div><dt>Preferred name</dt><dd>{employee.preferred_name || "—"}</dd></div>
            <div><dt>Date of birth</dt><dd>{displayDate(employee.date_of_birth)}</dd></div>
            <div><dt>Gender</dt><dd>{employee.gender ? labelFor(employee.gender) : "—"}</dd></div>
            <div><dt>Nationality</dt><dd>{employee.nationality || "—"}</dd></div>
            <div><dt>Marital status</dt><dd>{employee.marital_status ? labelFor(employee.marital_status) : "—"}</dd></div>
            <div><dt>National identification number</dt><dd>{employee.national_identification_number || "—"}</dd></div>
            <div><dt>Residential address</dt><dd>{primaryAddress ? [primaryAddress.line_1, primaryAddress.line_2, primaryAddress.city, primaryAddress.region, primaryAddress.postal_code, primaryAddress.country_code].filter(Boolean).join(", ") : "—"}</dd></div>
          </dl>
          {!canViewSensitive && <p className="employee-field-hint">Some personal fields are restricted by your role.</p>}
        </section>
      )}

      {activeTab === "employment" && (
        <div className="employee-profile-grid">
          <section className="employee-info-card">
            <div className="employee-card-heading"><BriefcaseBusiness size={17} /><div><h2>Employment details</h2><p>Current assignment</p></div></div>
            <dl className="employee-detail-list">
              <div><dt>Employee number</dt><dd>{employee.employee_number}</dd></div>
              <div><dt>Department</dt><dd>{employee.department ?? "Unassigned"}</dd></div>
              <div><dt>Position</dt><dd>{employee.position ?? "Unassigned"}</dd></div>
              <div><dt>Reporting manager</dt><dd>{employee.manager ?? "—"}</dd></div>
              <div><dt>Employment type</dt><dd>{labelFor(employee.employment_type)}</dd></div>
              <div><dt>Work location</dt><dd>{employee.work_location || "—"}</dd></div>
              <div><dt>Start date</dt><dd>{displayDate(employee.hire_date)}</dd></div>
              {canManageCompensation && employee.salary != null && <div><dt>Annual compensation</dt><dd>{Number(employee.salary).toLocaleString(undefined, { style: "currency", currency: employee.salary_currency || "USD" })}</dd></div>}
            </dl>
          </section>
          <section className="employee-info-card">
            <div className="employee-card-heading"><CalendarDays size={17} /><div><h2>Contract timeline</h2><p>Signed agreements and renewal dates</p></div></div>
            {canViewContracts ? (
              <button type="button" className="employee-text-button" onClick={() => setActiveTab("contracts")}>Review contracts</button>
            ) : <p className="employee-field-hint">Contract details are restricted by your role.</p>}
          </section>
        </div>
      )}

      {activeTab === "documents" && (
        <section className="employee-info-card">
          <div className="employee-card-heading"><FileText size={17} /><div><h2>Employee documents</h2><p>Private files are delivered only through authenticated API requests.</p></div></div>
          {canManage && (
            <form className="employee-document-upload" onSubmit={(event) => void uploadDocument(event)}>
              <label>Document type<select value={documentType} onChange={(event) => setDocumentType(event.target.value)}>{DOCUMENT_TYPES.map((type) => <option key={type.value} value={type.value}>{type.label}</option>)}</select></label>
              <label>Related contract<select value={documentContract} onChange={(event) => setDocumentContract(event.target.value)}><option value="">No contract association</option>{contractsQuery.data?.map((contract) => <option key={contract.id} value={contract.id}>{labelFor(contract.contract_type)} · {displayDate(contract.start_date)}</option>)}</select></label>
              <label>File<input name="document-file" type="file" accept=".pdf,.jpg,.jpeg,.png,.webp" required /></label>
              <button type="submit" className="employee-primary-button" disabled={uploading}>{uploading ? "Uploading…" : "Upload document"}</button>
              <small>PDF, JPEG, PNG, or WebP; maximum 10 MB.</small>
            </form>
          )}
          {documentsQuery.isPending ? <div className="employee-state compact" role="status">Loading documents…</div> :
            documentsQuery.isError ? <p className="employee-alert employee-alert-error" role="alert">{documentsQuery.error.message}</p> :
              documentsQuery.data.length === 0 ? <div className="employee-state compact">No documents have been added.</div> :
                <div className="employee-document-list">{documentsQuery.data.map((document) => (
                  <article className="employee-document-row" key={document.id}>
                    <span className="employee-document-icon"><FileText size={18} /></span>
                    <div><strong>{document.name}</strong><small>{labelFor(document.document_type)} · {displayDate(document.created_at)}</small></div>
                    <button type="button" className="employee-icon-action" disabled={!document.download_url || downloading === document.id} aria-label={`Download ${document.name}`} onClick={() => void downloadDocument(document)}><Download size={16} /></button>
                    {canManage && <button type="button" className="employee-icon-action danger" aria-label={`Delete ${document.name}`} onClick={() => void deleteDocument(document)}><Trash2 size={16} /></button>}
                  </article>
                ))}</div>
          }
        </section>
      )}

      {activeTab === "contracts" && (
        <section className="employee-info-card">
          <div className="employee-card-heading"><FileText size={17} /><div><h2>Employment contracts</h2><p>Contract records remain in history when renewed.</p></div></div>
          {canManage && (
            <form className="employee-contract-form" onSubmit={(event) => void (renewingContract ? renewContract(event) : createContract(event))}>
              <label>Contract type<select required value={contractType} onChange={(event) => setContractType(event.target.value)}><option value="permanent">Permanent</option><option value="fixed_term">Fixed term</option><option value="temporary">Temporary</option><option value="contractor">Contractor</option><option value="internship">Internship</option></select></label>
              {!renewingContract && <label>Status<select name="contract-status"><option value="active">Active</option><option value="draft">Draft</option></select></label>}
              <label>Start date<input type="date" required value={contractStart} onChange={(event) => setContractStart(event.target.value)} /></label>
              <label>End date<input type="date" min={contractStart || undefined} value={contractEnd} onChange={(event) => setContractEnd(event.target.value)} /></label>
              {renewingContract && <label className="employee-form-wide">Renewal reason<input name="renewal-reason" defaultValue="Contract renewal" required maxLength={500} /></label>}
              <div className="employee-form-wide employee-contract-actions">
                <button type="submit" className="employee-primary-button">{renewingContract ? "Renew contract" : "Add contract"}</button>
                {renewingContract && <button type="button" className="employee-secondary-button" onClick={() => setRenewingContract(null)}>Cancel renewal</button>}
              </div>
            </form>
          )}
          {contractsQuery.isPending ? <div className="employee-state compact" role="status">Loading contracts…</div> :
            contractsQuery.isError ? <p className="employee-alert employee-alert-error" role="alert">{contractsQuery.error.message}</p> :
              contractsQuery.data.length === 0 ? <div className="employee-state compact">No contracts are recorded.</div> :
                <div className="employee-contract-list">{contractsQuery.data.map((contract) => (
                  <article className="employee-contract-row" key={contract.id}>
                    <div className="employee-document-icon"><FileText size={18} /></div>
                    <div className="employee-contract-copy">
                      <strong>{labelFor(contract.contract_type)} contract</strong>
                      <small>{displayDate(contract.start_date)} – {displayDate(contract.end_date)}</small>
                    </div>
                    <span className={`employee-status-badge status-${contract.status}`}>{labelFor(contract.status)}</span>
                    {canManage && contract.status === "active" && (
                      <button
                        type="button"
                        className="employee-secondary-button compact-button"
                        onClick={() => {
                          setRenewingContract(contract);
                          setContractType(contract.contract_type);
                          const nextStart = contract.end_date
                            ? new Date(`${contract.end_date}T00:00:00`)
                            : new Date();
                          if (contract.end_date) nextStart.setDate(nextStart.getDate() + 1);
                          setContractStart(nextStart.toISOString().slice(0, 10));
                          setContractEnd("");
                        }}
                      >Renew</button>
                    )}
                  </article>
                ))}</div>
          }
        </section>
      )}

      {activeTab === "emergency" && (
        <section className="employee-info-card">
          <div className="employee-card-heading"><UserRound size={17} /><div><h2>Emergency contacts</h2><p>Restricted personal contact information.</p></div></div>
          {!employee.emergency_contacts?.length ? <div className="employee-state compact">No emergency contacts have been added.</div> :
            <div className="employee-document-list">{employee.emergency_contacts.map((contact, index) => (
              <article className="employee-document-row" key={`${contact.name}-${index}`}>
                <div><strong>{contact.name}</strong><small>{contact.relationship} · {contact.phone}{contact.email ? ` · ${contact.email}` : ""}{contact.address ? ` · ${contact.address}` : ""}</small></div>
              </article>
            ))}</div>}
        </section>
      )}

      {activeTab === "history" && (
        <section className="employee-info-card">
          <div className="employee-card-heading"><History size={17} /><div><h2>Employment history</h2><p>Important changes are recorded with effective dates and actors.</p></div></div>
          {historyQuery.isPending ? <div className="employee-state compact" role="status">Loading employment history…</div> :
            historyQuery.isError ? <p className="employee-alert employee-alert-error" role="alert">{historyQuery.error.message}</p> :
              historyQuery.data.length === 0 ? <div className="employee-state compact">No employment history has been recorded.</div> :
                <div className="employee-history-list">{historyQuery.data.map((event) => (
                  <article className="employee-history-row" key={event.id}>
                    <span className="employee-history-dot" />
                    <div><strong>{labelFor(event.event_type)}</strong><small>{displayDate(event.effective_date)} · {event.actor_name}</small>{event.reason && <p>{event.reason}</p>}</div>
                  </article>
                ))}</div>
          }
        </section>
      )}
    </section>
  );
}
