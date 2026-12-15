import { useQuery } from "@tanstack/react-query";
import { BriefcaseBusiness, MapPin, Search } from "lucide-react";
import { useMemo, useState, type FormEvent } from "react";
import { useParams } from "react-router-dom";
import { apiUrl, isRecordValue, readApiResponse } from "../../lib/apiClient";

type Vacancy = {
  id: string;
  title: string;
  department: string;
  job_description: string;
  responsibilities: string;
  qualifications: string;
  experience_requirements: string;
  required_skills: string[];
  employment_type: string;
  work_location: string;
  application_deadline: string | null;
  salary_range_visible: boolean;
  salary_min?: string;
  salary_max?: string;
};

type CareersResponse = {
  organization: { name: string; logo: string; website: string; country: string };
  departments: string[];
  vacancies: Vacancy[];
};

export function CareersPage() {
  const { organizationSlug = "" } = useParams();
  const [search, setSearch] = useState("");
  const [department, setDepartment] = useState("");
  const [location, setLocation] = useState("");
  const [selected, setSelected] = useState<Vacancy | null>(null);
  const query = useQuery({
    queryKey: ["public-careers", organizationSlug, search, department, location],
    queryFn: async () => {
      const params = new URLSearchParams();
      if (search) params.set("search", search);
      if (department) params.set("department", department);
      if (location) params.set("location", location);
      const suffix = params.toString() ? `?${params.toString()}` : "";
      const result = await readApiResponse(await fetch(
        apiUrl(`/api/v1/careers/${encodeURIComponent(organizationSlug)}/${suffix}`),
        { headers: { Accept: "application/json" } },
      ));
      if (!isRecordValue(result) || !isRecordValue(result.organization) || !Array.isArray(result.vacancies)) {
        throw new Error("The careers portal returned an invalid response.");
      }
      return result as unknown as CareersResponse;
    },
    enabled: Boolean(organizationSlug),
  });
  const organization = query.data?.organization;
  const vacancies = useMemo(() => query.data?.vacancies ?? [], [query.data]);

  return (
    <main className="careers-page">
      <header className="careers-header">
        <a className="brand careers-brand" href="/">
          <span className="brand-mark"><BriefcaseBusiness size={19} /></span>
          <span>{organization?.name ?? "Careers"}</span>
        </a>
        {organization?.website && <a className="careers-company-link" href={organization.website} target="_blank" rel="noreferrer">Company website</a>}
      </header>
      <section className="careers-hero">
        <div className="eyebrow">CAREERS AT {organization?.name?.toUpperCase() ?? "OUR ORGANIZATION"}</div>
        <h1>Find work that makes a difference.</h1>
        <p>Explore current opportunities and apply directly through our secure careers portal.</p>
        <div className="careers-search-panel">
          <label><Search size={16} /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Job title or keyword" aria-label="Search vacancies" /></label>
          <select value={department} onChange={(event) => setDepartment(event.target.value)} aria-label="Filter by department">
            <option value="">All departments</option>
            {(query.data?.departments ?? []).map((name) => <option value={name} key={name}>{name}</option>)}
          </select>
          <label><MapPin size={15} /><input value={location} onChange={(event) => setLocation(event.target.value)} placeholder="Location" aria-label="Filter by location" /></label>
        </div>
      </section>
      <section className="careers-results">
        <div className="careers-results-heading"><div><h2>Open positions</h2><p>{vacancies.length} opportunities currently accepting applications</p></div></div>
        {query.isPending && <div className="employee-state">Loading current vacancies…</div>}
        {query.isError && <div className="auth-error" role="alert">{query.error instanceof Error ? query.error.message : "The careers page could not be loaded."}</div>}
        {!query.isPending && !query.isError && !vacancies.length && <div className="employee-state">There are no open vacancies matching your search.</div>}
        <div className="careers-grid">
          {vacancies.map((vacancy) => <article className="careers-vacancy" key={vacancy.id}>
            <div className="careers-vacancy-symbol"><BriefcaseBusiness size={18} /></div>
            <div className="careers-vacancy-content">
              <span className="careers-department">{vacancy.department}</span>
              <h3>{vacancy.title}</h3>
              <p>{vacancy.job_description}</p>
              <div className="careers-tags"><span>{vacancy.employment_type.replaceAll("_", " ")}</span>{vacancy.work_location && <span><MapPin size={12} />{vacancy.work_location}</span>}</div>
              {vacancy.salary_range_visible && (vacancy.salary_min || vacancy.salary_max) && <small className="careers-salary">{vacancy.salary_min ?? "—"} – {vacancy.salary_max ?? "—"}</small>}
            </div>
            <button type="button" className="employee-primary-button" onClick={() => setSelected(vacancy)}>View & apply</button>
          </article>)}
        </div>
      </section>
      <footer className="careers-footer"><span>SmartHR Careers</span><span>{organization?.country ?? ""}</span></footer>
      {selected && <ApplicationDialog
        organizationSlug={organizationSlug}
        vacancy={selected}
        onClose={() => setSelected(null)}
      />}
    </main>
  );
}

function ApplicationDialog({ organizationSlug, vacancy, onClose }: {
  organizationSlug: string;
  vacancy: Vacancy;
  onClose: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    const form = event.currentTarget;
    const data = new FormData(form);
    try {
      await readApiResponse(await fetch(apiUrl(
        `/api/v1/careers/${encodeURIComponent(organizationSlug)}/vacancies/${encodeURIComponent(vacancy.id)}/apply/`,
      ), { method: "POST", body: data }));
      setSuccess(true);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Application could not be submitted.");
    } finally {
      setBusy(false);
    }
  }

  return <div className="recruitment-modal-backdrop" role="presentation" onClick={onClose}>
    <section className="panel recruitment-modal careers-application-dialog" role="dialog" aria-modal="true" aria-label={`Apply for ${vacancy.title}`} onClick={(event) => event.stopPropagation()}>
      <div className="panel-heading"><div><span className="careers-department">{vacancy.department}</span><h2>{vacancy.title}</h2></div><button className="employee-secondary-button" type="button" onClick={onClose}>Close</button></div>
      {!success ? <>
        <div className="careers-description"><p>{vacancy.job_description}</p>{vacancy.responsibilities && <p><strong>Responsibilities:</strong> {vacancy.responsibilities}</p>}{vacancy.qualifications && <p><strong>Qualifications:</strong> {vacancy.qualifications}</p>}{vacancy.experience_requirements && <p><strong>Experience:</strong> {vacancy.experience_requirements}</p>}</div>
        <form className="organization-form careers-application-form" onSubmit={(event) => void submit(event)}>
          <div className="organization-fields">
            <label className="organization-field">Full name<input name="full_name" required autoComplete="name" /></label>
            <label className="organization-field">Email<input name="email" type="email" required autoComplete="email" /></label>
            <label className="organization-field">Phone<input name="phone" type="tel" autoComplete="tel" /></label>
            <label className="organization-field">Nationality<input name="nationality" autoComplete="country-name" /></label>
            <label className="organization-field is-wide">Address<input name="address" autoComplete="street-address" /></label>
            <label className="organization-field is-wide">Cover letter<textarea name="cover_letter_text" maxLength={8000} /></label>
            <label className="organization-field">CV / résumé (PDF)<input name="resume" type="file" accept="application/pdf,.pdf" required /></label>
            <label className="organization-field">Cover letter file (PDF)<input name="cover_letter" type="file" accept="application/pdf,.pdf" /></label>
            <label className="recruitment-honeypot" aria-hidden="true">Website<input name="website" tabIndex={-1} autoComplete="off" /></label>
          </div>
          {error && <div className="auth-error" role="alert">{error}</div>}
          <div className="organization-form-actions"><button className="employee-primary-button" type="submit" disabled={busy}>{busy ? "Submitting…" : "Submit application"}</button></div>
          <p className="careers-privacy-note">Your application documents are stored privately and reviewed only by authorized recruitment staff.</p>
        </form>
      </> : <div className="careers-submitted"><span>✓</span><h3>Application received</h3><p>Thank you for applying. Your application has been submitted securely.</p><button className="employee-primary-button" type="button" onClick={onClose}>Done</button></div>}
    </section>
  </div>;
}
