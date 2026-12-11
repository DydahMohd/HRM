import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, Check, UserPlus } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import {
  employeePath,
  fetchAllEmployees,
  fetchBranches,
  fetchDepartments,
  fetchEmployee,
  fetchPositions,
  fetchWorkLocations,
  type EmployeeDetail,
} from "./employeesApi";

type FormValues = {
  employee_number: string;
  first_name: string;
  middle_name: string;
  last_name: string;
  preferred_name: string;
  date_of_birth: string;
  gender: string;
  nationality: string;
  marital_status: string;
  national_identification_number: string;
  email: string;
  phone: string;
  address_line_1: string;
  address_line_2: string;
  city: string;
  region: string;
  postal_code: string;
  country_code: string;
  department: string;
  position: string;
  manager: string;
  branch: string;
  work_location_record: string;
  employment_type: string;
  status: string;
  hire_date: string;
  work_location: string;
  salary: string;
  salary_currency: string;
  contract_type: string;
  contract_status: string;
  contract_start_date: string;
  contract_end_date: string;
  change_reason: string;
  emergency_name: string;
  emergency_relationship: string;
  emergency_phone: string;
  emergency_email: string;
  emergency_address: string;
};

const EMPTY_FORM: FormValues = {
  employee_number: "",
  first_name: "",
  middle_name: "",
  last_name: "",
  preferred_name: "",
  date_of_birth: "",
  gender: "",
  nationality: "",
  marital_status: "",
  national_identification_number: "",
  email: "",
  phone: "",
  address_line_1: "",
  address_line_2: "",
  city: "",
  region: "",
  postal_code: "",
  country_code: "",
  department: "",
  position: "",
  manager: "",
  branch: "",
  work_location_record: "",
  employment_type: "full_time",
  status: "active",
  hire_date: new Date().toISOString().slice(0, 10),
  work_location: "",
  salary: "",
  salary_currency: "",
  contract_type: "permanent",
  contract_status: "active",
  contract_start_date: "",
  contract_end_date: "",
  change_reason: "",
  emergency_name: "",
  emergency_relationship: "",
  emergency_phone: "",
  emergency_email: "",
  emergency_address: "",
};

const STEPS = [
  { title: "Personal", description: "Identity and personal details" },
  { title: "Contact", description: "Contact information and address" },
  { title: "Employment", description: "Role, department, and contract" },
  { title: "Emergency", description: "Emergency contact details" },
];

function firstContact(employee: EmployeeDetail, kind: string) {
  return employee.contacts?.find((contact) => contact.kind === kind)?.value ?? "";
}

function hydrate(employee: EmployeeDetail): FormValues {
  const address = employee.addresses?.find((item) => item.is_primary) ?? employee.addresses?.[0];
  const emergency = employee.emergency_contacts?.[0];
  return {
    ...EMPTY_FORM,
    employee_number: employee.employee_number,
    first_name: employee.first_name,
    middle_name: employee.middle_name,
    last_name: employee.last_name,
    preferred_name: employee.preferred_name,
    date_of_birth: employee.date_of_birth ?? "",
    gender: employee.gender ?? "",
    nationality: employee.nationality ?? "",
    marital_status: employee.marital_status ?? "",
    national_identification_number: employee.national_identification_number ?? "",
    email: firstContact(employee, "work_email") || employee.email || "",
    phone: firstContact(employee, "mobile") || employee.phone || "",
    address_line_1: address?.line_1 ?? "",
    address_line_2: address?.line_2 ?? "",
    city: address?.city ?? "",
    region: address?.region ?? "",
    postal_code: address?.postal_code ?? "",
    country_code: address?.country_code ?? "",
    department: employee.department_id ?? "",
    position: employee.position_id ?? "",
    manager: employee.manager_id ?? "",
    branch: employee.branch_id ?? "",
    work_location_record: employee.work_location_id ?? "",
    employment_type: employee.employment_type,
    status: employee.status,
    hire_date: employee.hire_date,
    work_location: employee.work_location ?? "",
    salary: employee.salary ?? "",
    salary_currency: employee.salary_currency ?? "",
    change_reason: "",
    emergency_name: emergency?.name ?? "",
    emergency_relationship: emergency?.relationship ?? "",
    emergency_phone: emergency?.phone ?? "",
    emergency_email: emergency?.email ?? "",
    emergency_address: emergency?.address ?? "",
  };
}

export function EmployeeFormPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { apiRequest, session } = useAuth();
  const [values, setValues] = useState<FormValues>(EMPTY_FORM);
  const [step, setStep] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [loadedId, setLoadedId] = useState<string | null>(null);
  const stepRef = useRef<HTMLDivElement>(null);
  const canManageCompensation = session?.user.roles.some(
    (role) => ["Super Administrator", "HR Administrator"].includes(role),
  ) ?? false;

  const employeeQuery = useQuery({
    queryKey: ["employee", id],
    queryFn: ({ signal }) => fetchEmployee(apiRequest, id!, signal),
    enabled: Boolean(id),
  });
  const departmentsQuery = useQuery({
    queryKey: ["employee-departments"],
    queryFn: ({ signal }) => fetchDepartments(apiRequest, signal),
  });
  const positionsQuery = useQuery({
    queryKey: ["employee-positions"],
    queryFn: ({ signal }) => fetchPositions(apiRequest, signal),
  });
  const managersQuery = useQuery({
    queryKey: ["employee-manager-options"],
    queryFn: () => fetchAllEmployees(apiRequest, { ordering: "last_name" }),
  });
  const branchesQuery = useQuery({
    queryKey: ["employee-branches"],
    queryFn: ({ signal }) => fetchBranches(apiRequest, signal),
  });
  const workLocationsQuery = useQuery({
    queryKey: ["employee-work-locations"],
    queryFn: ({ signal }) => fetchWorkLocations(apiRequest, signal),
  });

  useEffect(() => {
    if (!employeeQuery.data || loadedId === id) return;
    setValues(hydrate(employeeQuery.data));
    setLoadedId(id ?? null);
  }, [employeeQuery.data, id, loadedId]);

  function update<K extends keyof FormValues>(key: K, value: FormValues[K]) {
    setValues((current) => ({ ...current, [key]: value }));
  }

  function stepIsValid() {
    const fields = stepRef.current?.querySelectorAll<HTMLInputElement | HTMLSelectElement>("input, select, textarea");
    if (!fields) return true;
    for (const field of fields) {
      if (!field.checkValidity()) {
        field.reportValidity();
        field.focus();
        return false;
      }
    }
    return true;
  }

  function buildPayload(employee?: EmployeeDetail) {
    const contactsExtra = employee?.contacts?.filter(
      (contact) => !["work_email", "mobile"].includes(contact.kind),
    ) ?? [];
    const addressExtra = employee?.addresses?.filter(
      (address) => address !== (employee.addresses?.find((item) => item.is_primary) ?? employee.addresses?.[0]),
    ) ?? [];
    const emergencyExtra = employee?.emergency_contacts?.slice(1) ?? [];
    const contacts = [
      ...contactsExtra,
      ...(values.email.trim()
        ? [{ kind: "work_email", value: values.email.trim(), is_primary: true }]
        : []),
      ...(values.phone.trim()
        ? [{ kind: "mobile", value: values.phone.trim(), is_primary: true }]
        : []),
    ];
    const hasAddress = Boolean(values.address_line_1.trim() || values.city.trim());
    const addresses = [
      ...addressExtra,
      ...(hasAddress
        ? [{
            kind: "home",
            line_1: values.address_line_1.trim(),
            line_2: values.address_line_2.trim(),
            city: values.city.trim(),
            region: values.region.trim(),
            postal_code: values.postal_code.trim(),
            country_code: values.country_code.trim().toUpperCase(),
            is_primary: true,
          }]
        : []),
    ];
    const emergencyContacts = [
      ...emergencyExtra,
      ...(values.emergency_name.trim()
        ? [{
            name: values.emergency_name.trim(),
            relationship: values.emergency_relationship.trim(),
            phone: values.emergency_phone.trim(),
            email: values.emergency_email.trim(),
            address: values.emergency_address.trim(),
            priority: 1,
          }]
        : []),
    ];
    const payload: Record<string, unknown> = {
      employee_number: values.employee_number.trim(),
      first_name: values.first_name.trim(),
      middle_name: values.middle_name.trim(),
      last_name: values.last_name.trim(),
      preferred_name: values.preferred_name.trim(),
      hire_date: values.hire_date,
      employment_type: values.employment_type,
      work_location: values.work_location.trim(),
      department: values.department || null,
      position: values.position || null,
      manager: values.manager || null,
      branch: values.branch || null,
      work_location_record: values.work_location_record || null,
      contacts,
      addresses,
      emergency_contacts: emergencyContacts,
    };
    if (!id) payload.status = values.status;
    if (
      canManageCompensation &&
      (values.salary !== (employee?.salary ?? "") ||
        values.salary_currency.toUpperCase() !== (employee?.salary_currency ?? ""))
    ) {
      payload.salary = values.salary.trim() ? values.salary.trim() : null;
      payload.salary_currency = values.salary.trim() ? values.salary_currency.trim().toUpperCase() : "";
    }
    if (values.change_reason.trim()) payload.change_reason = values.change_reason.trim();
    if (values.date_of_birth) payload.date_of_birth = values.date_of_birth;
    if (values.gender) payload.gender = values.gender;
    if (values.nationality.trim()) payload.nationality = values.nationality.trim();
    if (values.marital_status) payload.marital_status = values.marital_status;
    if (values.national_identification_number.trim()) {
      payload.national_identification_number = values.national_identification_number.trim();
    }
    if (!id && values.contract_start_date) {
      payload.initial_contract = {
        contract_type: values.contract_type,
        status: values.contract_status,
        start_date: values.contract_start_date,
        end_date: values.contract_end_date || null,
      };
    }
    return payload;
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!stepIsValid()) return;
    setError(null);
    setSaving(true);
    try {
      const payload = buildPayload(employeeQuery.data);
      const saved = await apiRequest(id ? `${employeePath(id)}/` : "/api/v1/employees/", {
        method: id ? "PATCH" : "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (typeof saved !== "object" || saved === null || !("id" in saved) || typeof saved.id !== "string") {
        throw new Error("The employee service returned an invalid response.");
      }
      await queryClient.invalidateQueries({ queryKey: ["employees"] });
      await queryClient.invalidateQueries({ queryKey: ["employee", saved.id] });
      navigate(`/employees/${saved.id}`, { replace: true });
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "The employee record could not be saved.");
    } finally {
      setSaving(false);
    }
  }

  if (id && employeeQuery.isPending) {
    return <div className="employee-state" role="status">Loading employee profile…</div>;
  }
  if (id && employeeQuery.isError) {
    return <p className="employee-alert employee-alert-error" role="alert">{employeeQuery.error.message}</p>;
  }
  if (departmentsQuery.isError || positionsQuery.isError || managersQuery.isError || branchesQuery.isError || workLocationsQuery.isError) {
    return <p className="employee-alert employee-alert-error" role="alert">Required employee form options could not be loaded.</p>;
  }

  const filteredPositions = positionsQuery.data?.filter(
    (position) => !values.department || position.department === values.department,
  ) ?? [];
  const filteredWorkLocations = workLocationsQuery.data?.filter(
    (location) => !location.branch || location.branch === values.branch,
  ) ?? [];

  return (
    <section className="employee-page employee-form-page">
      <Link to={id ? `/employees/${id}` : "/employees"} className="employee-back-link">
        <ArrowLeft size={15} /> Back to {id ? "employee profile" : "directory"}
      </Link>
      <div className="page-heading employee-page-heading">
        <div>
          <div className="eyebrow">{id ? "EMPLOYEE RECORD" : "PEOPLE OPERATIONS"}</div>
          <h1>{id ? "Edit employee" : "Add employee"}</h1>
          <p className="page-subtitle">Complete the required details to create a reliable employee record.</p>
        </div>
        <span className="employee-form-step-count">Step {step + 1} of {STEPS.length}</span>
      </div>

      <div className="employee-form-layout">
        <aside className="employee-form-steps" aria-label="Registration steps">
          {STEPS.map((item, index) => (
            <div key={item.title} className={`employee-step ${step === index ? "is-current" : ""} ${step > index ? "is-complete" : ""}`}>
              <span>{step > index ? <Check size={14} /> : index + 1}</span>
              <div><strong>{item.title}</strong><small>{item.description}</small></div>
            </div>
          ))}
        </aside>

        <form className="employee-form-card" onSubmit={(event) => void submit(event)}>
          <div className="employee-form-card-heading">
            <span className="employee-table-icon"><UserPlus size={17} /></span>
            <div><h2>{STEPS[step].title} information</h2><p>{STEPS[step].description}</p></div>
          </div>
          {error && <p className="employee-alert employee-alert-error" role="alert">{error}</p>}

          <div className="employee-form-fields" ref={stepRef}>
            {step === 0 && (
              <>
                <label>Employee number<input required maxLength={40} value={values.employee_number} onChange={(event) => update("employee_number", event.target.value)} /></label>
                <label>First name<input required maxLength={100} autoComplete="given-name" value={values.first_name} onChange={(event) => update("first_name", event.target.value)} /></label>
                <label>Middle name<input maxLength={100} value={values.middle_name} onChange={(event) => update("middle_name", event.target.value)} /></label>
                <label>Last name<input required maxLength={100} autoComplete="family-name" value={values.last_name} onChange={(event) => update("last_name", event.target.value)} /></label>
                <label>Preferred name<input maxLength={100} value={values.preferred_name} onChange={(event) => update("preferred_name", event.target.value)} /></label>
                <label>Date of birth<input type="date" max={new Date().toISOString().slice(0, 10)} value={values.date_of_birth} onChange={(event) => update("date_of_birth", event.target.value)} /></label>
                <label>Gender<select value={values.gender} onChange={(event) => update("gender", event.target.value)}><option value="">Select</option><option value="female">Female</option><option value="male">Male</option><option value="non_binary">Non-binary</option><option value="self_described">Self-described</option><option value="prefer_not_to_say">Prefer not to say</option></select></label>
                <label>Nationality<input maxLength={80} value={values.nationality} onChange={(event) => update("nationality", event.target.value)} /></label>
                <label>Marital status<select value={values.marital_status} onChange={(event) => update("marital_status", event.target.value)}><option value="">Select</option><option value="single">Single</option><option value="married">Married</option><option value="divorced">Divorced</option><option value="widowed">Widowed</option><option value="other">Other</option></select></label>
                <label className="employee-form-wide">National identification number<span className="employee-field-hint">Encrypted when stored and only visible to authorized HR staff.</span><input maxLength={80} autoComplete="off" value={values.national_identification_number} onChange={(event) => update("national_identification_number", event.target.value)} /></label>
              </>
            )}
            {step === 1 && (
              <>
                <label>Work email<input type="email" required autoComplete="email" maxLength={254} value={values.email} onChange={(event) => update("email", event.target.value)} /></label>
                <label>Phone<input type="tel" maxLength={40} autoComplete="tel" value={values.phone} onChange={(event) => update("phone", event.target.value)} /></label>
                <label className="employee-form-wide">Address line 1<input maxLength={180} autoComplete="address-line1" value={values.address_line_1} onChange={(event) => update("address_line_1", event.target.value)} /></label>
                <label className="employee-form-wide">Address line 2<input maxLength={180} autoComplete="address-line2" value={values.address_line_2} onChange={(event) => update("address_line_2", event.target.value)} /></label>
                <label>City<input maxLength={100} autoComplete="address-level2" value={values.city} onChange={(event) => update("city", event.target.value)} /></label>
                <label>State / region<input maxLength={100} value={values.region} onChange={(event) => update("region", event.target.value)} /></label>
                <label>Postal code<input maxLength={24} autoComplete="postal-code" value={values.postal_code} onChange={(event) => update("postal_code", event.target.value)} /></label>
                <label>Country code<span className="employee-field-hint">Two-letter ISO code</span><input maxLength={2} pattern="[A-Za-z]{2}" autoComplete="country" value={values.country_code} onChange={(event) => update("country_code", event.target.value)} /></label>
              </>
            )}
            {step === 2 && (
              <>
                <label>Department<select value={values.department} onChange={(event) => { update("department", event.target.value); update("position", ""); }}><option value="">Unassigned</option>{departmentsQuery.data?.filter((department) => department.status === "active").map((department) => <option key={department.id} value={department.id}>{department.name}</option>)}</select></label>
                <label>Position<select value={values.position} onChange={(event) => update("position", event.target.value)}><option value="">Unassigned</option>{filteredPositions.filter((position) => position.status === "active").map((position) => <option key={position.id} value={position.id}>{position.title}</option>)}</select></label>
                <label>Reporting manager<select value={values.manager} onChange={(event) => update("manager", event.target.value)}><option value="">No manager</option>{(managersQuery.data ?? []).filter((manager) => manager.id !== id && manager.status === "active").map((manager) => <option key={manager.id} value={manager.id}>{manager.full_name} · {manager.employee_number}</option>)}</select></label>
                <label>Employment type<select required value={values.employment_type} onChange={(event) => update("employment_type", event.target.value)}><option value="full_time">Full time</option><option value="part_time">Part time</option><option value="fixed_term">Fixed term</option><option value="temporary">Temporary</option><option value="contractor">Contractor</option><option value="intern">Intern</option></select></label>
                <label>Joining date<input type="date" required value={values.hire_date} onChange={(event) => update("hire_date", event.target.value)} /></label>
                <label>Employment status<select required value={values.status} disabled={Boolean(id)} onChange={(event) => update("status", event.target.value)}><option value="active">Active</option><option value="on_leave">On leave</option><option value="inactive">Inactive</option><option value="suspended">Suspended</option></select></label>
                <label>Branch<select value={values.branch} onChange={(event) => { update("branch", event.target.value); update("work_location_record", ""); }}><option value="">Unassigned</option>{branchesQuery.data?.filter((branch) => branch.status === "active").map((branch) => <option key={branch.id} value={branch.id}>{branch.name} · {branch.code}</option>)}</select></label>
                <label>Work location<select value={values.work_location_record} onChange={(event) => update("work_location_record", event.target.value)}><option value="">Not specified</option>{filteredWorkLocations.filter((location) => location.status === "active").map((location) => <option key={location.id} value={location.id}>{location.name} · {location.kind}</option>)}</select></label>
                <label className="employee-form-wide">Work location details<input maxLength={180} value={values.work_location} onChange={(event) => update("work_location", event.target.value)} /></label>
                {canManageCompensation && (
                  <>
                    <label>Annual compensation<input type="number" min="0" step="0.01" value={values.salary} onChange={(event) => update("salary", event.target.value)} /></label>
                    <label>Currency code<input maxLength={3} pattern="[A-Za-z]{3}" value={values.salary_currency} onChange={(event) => update("salary_currency", event.target.value.toUpperCase())} /></label>
                  </>
                )}
                {!id && (
                  <>
                    <label>Contract type<select value={values.contract_type} onChange={(event) => update("contract_type", event.target.value)}><option value="permanent">Permanent</option><option value="fixed_term">Fixed term</option><option value="temporary">Temporary</option><option value="contractor">Contractor</option><option value="internship">Internship</option></select></label>
                    <label>Contract status<select value={values.contract_status} onChange={(event) => update("contract_status", event.target.value)}><option value="active">Active</option><option value="draft">Draft</option></select></label>
                    <label>Contract start date<input type="date" value={values.contract_start_date} onChange={(event) => update("contract_start_date", event.target.value)} /></label>
                    <label>Contract end date<input type="date" min={values.contract_start_date || undefined} value={values.contract_end_date} onChange={(event) => update("contract_end_date", event.target.value)} /></label>
                  </>
                )}
                {id && (
                  values.department !== (employeeQuery.data?.department_id ?? "") ||
                  values.position !== (employeeQuery.data?.position_id ?? "") ||
                  values.manager !== (employeeQuery.data?.manager_id ?? "") ||
                  values.branch !== (employeeQuery.data?.branch_id ?? "") ||
                  values.work_location_record !== (employeeQuery.data?.work_location_id ?? "") ||
                  values.work_location !== (employeeQuery.data?.work_location ?? "") ||
                  (canManageCompensation && (values.salary !== (employeeQuery.data?.salary ?? "") || values.salary_currency.toUpperCase() !== (employeeQuery.data?.salary_currency ?? "")))
                ) && (
                  <label className="employee-form-wide">Reason for employment change<input required maxLength={500} value={values.change_reason} onChange={(event) => update("change_reason", event.target.value)} placeholder="Why is this employment information changing?" /></label>
                )}
              </>
            )}
            {step === 3 && (
              <>
                <label>Contact name<input maxLength={180} value={values.emergency_name} onChange={(event) => update("emergency_name", event.target.value)} /></label>
                <label>Relationship<input maxLength={60} value={values.emergency_relationship} onChange={(event) => update("emergency_relationship", event.target.value)} /></label>
                <label>Phone number<input type="tel" maxLength={40} value={values.emergency_phone} onChange={(event) => update("emergency_phone", event.target.value)} /></label>
                <label>Email<input type="email" maxLength={254} value={values.emergency_email} onChange={(event) => update("emergency_email", event.target.value)} /></label>
                <label className="employee-form-wide">Address<input maxLength={350} value={values.emergency_address} onChange={(event) => update("emergency_address", event.target.value)} /></label>
              </>
            )}
          </div>

          <div className="employee-form-actions">
            <button type="button" className="employee-secondary-button" disabled={step === 0 || saving} onClick={() => setStep((current) => Math.max(0, current - 1))}>
              <ArrowLeft size={15} /> Previous
            </button>
            {step < STEPS.length - 1 ? (
              <button type="button" className="employee-primary-button" onClick={() => { if (stepIsValid()) setStep((current) => current + 1); }}>
                Continue <ArrowRight size={15} />
              </button>
            ) : (
              <button type="submit" className="employee-primary-button" disabled={saving}>
                {saving ? "Saving…" : id ? "Save employee" : "Create employee"} <Check size={15} />
              </button>
            )}
          </div>
        </form>
      </div>
    </section>
  );
}
