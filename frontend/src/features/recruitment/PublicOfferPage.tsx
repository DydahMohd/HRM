import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, FileCheck2 } from "lucide-react";
import { useState } from "react";
import { useParams } from "react-router-dom";
import { apiUrl, isRecordValue, readApiResponse } from "../../lib/apiClient";

export function PublicOfferPage() {
  const { token = "" } = useParams();
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const query = useQuery({
    queryKey: ["candidate-job-offer", token],
    queryFn: async () => {
      const value = await readApiResponse(await fetch(apiUrl(`/api/v1/recruitment/public-offers/${encodeURIComponent(token)}/`)));
      if (!isRecordValue(value)) throw new Error("The offer service returned invalid information.");
      return value;
    },
    enabled: Boolean(token),
  });

  async function respond(response: "accepted" | "rejected") {
    setBusy(true);
    setError("");
    try {
      await readApiResponse(await fetch(apiUrl(`/api/v1/recruitment/public-offers/${encodeURIComponent(token)}/`), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ response }),
      }));
      setNotice(response === "accepted"
        ? "Offer accepted. The organization will guide you through the required onboarding tasks."
        : "Your response has been recorded. Thank you for letting us know.");
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Your response could not be recorded.");
    } finally {
      setBusy(false);
    }
  }

  return <main className="public-offer-page">
    <header className="careers-header"><a className="brand careers-brand" href="/"><span className="brand-mark"><FileCheck2 size={19} /></span><span>SmartHR</span></a><span className="public-offer-secure">Private offer link</span></header>
    <section className="public-offer-card panel">
      {query.isPending && <div className="employee-state">Loading your offer…</div>}
      {query.isError && <div className="auth-error" role="alert">{query.error instanceof Error ? query.error.message : "This offer link is unavailable."}</div>}
      {query.data && !notice && <>
        <div className="public-offer-icon"><FileCheck2 size={23} /></div>
        <div className="eyebrow">EMPLOYMENT OFFER</div>
        <h1>Congratulations, {String(query.data.candidate_name ?? "Candidate")}.</h1>
        <p className="page-subtitle">{String(query.data.organization ?? "The organization")} is pleased to offer you a position.</p>
        <dl className="public-offer-details">
          <div><dt>Position</dt><dd>{String(query.data.position ?? "—")}</dd></div>
          <div><dt>Department</dt><dd>{String(query.data.department ?? "—")}</dd></div>
          <div><dt>Proposed salary</dt><dd>{String(query.data.currency ?? "")} {String(query.data.proposed_salary ?? "—")}</dd></div>
          <div><dt>Employment type</dt><dd>{String(query.data.employment_type ?? "—").replaceAll("_", " ")}</dd></div>
          <div><dt>Contract duration</dt><dd>{String(query.data.contract_duration || "Not specified")}</dd></div>
          <div><dt>Proposed start date</dt><dd>{String(query.data.start_date ?? "—")}</dd></div>
          <div><dt>Respond by</dt><dd>{String(query.data.expires_at ?? "—")}</dd></div>
        </dl>
        {Array.isArray(query.data.allowances) && query.data.allowances.length > 0 && <div className="public-offer-allowances"><h2>Allowances</h2>{query.data.allowances.filter(isRecordValue).map((item, index) => <p key={index}>{String(item.name)} <strong>{String(item.amount ?? item.value ?? "")}</strong></p>)}</div>}
        {error && <div className="auth-error" role="alert">{error}</div>}
        <div className="public-offer-actions"><button className="employee-primary-button" disabled={busy} onClick={() => void respond("accepted")}><CheckCircle2 size={15} /> Accept offer</button><button className="employee-secondary-button" disabled={busy} onClick={() => void respond("rejected")}>Decline offer</button></div>
        <p className="careers-privacy-note">This private link is intended only for the named candidate. Onboarding begins after acceptance.</p>
      </>}
      {notice && <div className="careers-submitted"><span>✓</span><h3>Response recorded</h3><p>{notice}</p></div>}
    </section>
  </main>;
}
