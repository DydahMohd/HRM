import { useMemo, useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CircleAlert, Download, Landmark, Play, Plus, ShieldCheck, WalletCards } from "lucide-react";
import { useAuth } from "../auth/AuthContext";
import { isRecordValue } from "../../lib/apiClient";

type Tab = "dashboard" | "periods" | "salaries" | "rules" | "loans";
type Row = Record<string, unknown> & { id: string };
type Page<T> = { count: number; results: T[] };

async function fetchPage<T>(apiRequest: ReturnType<typeof useAuth>["apiRequest"], path: string): Promise<Page<T>> {
  const result = await apiRequest(path);
  if (!isRecordValue(result) || typeof result.count !== "number" || !Array.isArray(result.results)) {
    throw new Error("The payroll service returned an invalid response.");
  }
  return { count: result.count, results: result.results as T[] };
}

async function fetchAll<T>(apiRequest: ReturnType<typeof useAuth>["apiRequest"], path: string) {
  const output: T[] = [];
  let page = 1;
  let count = 0;
  do {
    const join = path.includes("?") ? "&" : "?";
    const result = await fetchPage<T>(apiRequest, `${path}${join}page=${page}&page_size=100`);
    output.push(...result.results);
    count = result.count;
    page += 1;
  } while (output.length < count);
  return output;
}

function text(value: unknown) {
  return typeof value === "string" ? value.replaceAll("_", " ") : "—";
}

export function PayrollPage() {
  const { apiRequest, session } = useAuth();
  const client = useQueryClient();
  const roles = session?.user.roles ?? [];
  const canManage = roles.some((role) =>
    ["Super Administrator", "HR Administrator", "HR Officer", "Payroll Officer", "Finance Manager", "Authorized Approver"].includes(role),
  );
  const [tab, setTab] = useState<Tab>(canManage ? "dashboard" : "periods");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [periodDraft, setPeriodDraft] = useState({ year: String(new Date().getFullYear()), month: String(new Date().getMonth() + 1), payment_date: "", jurisdiction: "tz_mainland" });
  const [salaryDraft, setSalaryDraft] = useState({ employee: "", structure: "", basic_salary: "", effective_from: "", bank_name: "", account_holder: "", bank_account: "", payment_method: "bank" });
  const [loanDraft, setLoanDraft] = useState({ employee: "", principal: "", monthly_repayment: "", start_date: "", reason: "" });

  const periodsQuery = useQuery({
    queryKey: ["payroll-periods"],
    queryFn: () => fetchAll<Row>(apiRequest, "/api/v1/payroll/periods/"),
  });
  const runsQuery = useQuery({
    queryKey: ["payroll-runs"],
    enabled: tab === "periods",
    queryFn: () => fetchAll<Row>(apiRequest, "/api/v1/payroll/runs/"),
  });
  const salaryQuery = useQuery({
    queryKey: ["payroll-salaries"],
    enabled: canManage && tab === "salaries",
    queryFn: () => fetchAll<Row>(apiRequest, "/api/v1/payroll/salaries/"),
  });
  const rulesQuery = useQuery({
    queryKey: ["payroll-rules"],
    enabled: canManage && tab === "rules",
    queryFn: () => fetchAll<Row>(apiRequest, "/api/v1/payroll/statutory-rules/"),
  });
  const loansQuery = useQuery({
    queryKey: ["payroll-loans"],
    enabled: canManage && tab === "loans",
    queryFn: () => fetchAll<Row>(apiRequest, "/api/v1/payroll/loans/"),
  });
  const dashboardQuery = useQuery({
    queryKey: ["payroll-dashboard"],
    enabled: canManage && tab === "dashboard",
    queryFn: () => apiRequest("/api/v1/payroll/dashboard/"),
  });
  const directoryQuery = useQuery({
    queryKey: ["payroll-directory"],
    enabled: canManage && (tab === "salaries" || tab === "loans"),
    queryFn: async () => ({
      employees: await fetchAll<Row>(apiRequest, "/api/v1/employees/"),
      structures: await fetchAll<Row>(apiRequest, "/api/v1/payroll/salary-structures/"),
    }),
  });

  const dashboard = isRecordValue(dashboardQuery.data) ? dashboardQuery.data : {};
  const periodOptions = useMemo(() => periodsQuery.data ?? [], [periodsQuery.data]);

  async function createPeriod(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    const year = Number(periodDraft.year);
    const month = Number(periodDraft.month);
    const last = new Date(year, month, 0).getDate();
    try {
      await apiRequest("/api/v1/payroll/periods/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          year,
          month,
          start_date: `${year}-${String(month).padStart(2, "0")}-01`,
          end_date: `${year}-${String(month).padStart(2, "0")}-${last}`,
          payment_date: periodDraft.payment_date,
          jurisdiction: periodDraft.jurisdiction,
        }),
      });
      setNotice("Payroll period created.");
      await client.invalidateQueries({ queryKey: ["payroll-periods"] });
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "Could not create payroll period.");
    }
  }

  async function periodAction(period: Row, action: "process" | "submit" | "approve" | "reject" | "lock") {
    setError("");
    try {
      await apiRequest(`/api/v1/payroll/periods/${encodeURIComponent(period.id)}/${action}/`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ comments: action === "approve" || action === "reject" ? "Reviewed in payroll workflow" : "" }),
      });
      setNotice(`Payroll period ${action === "lock" ? "locked" : action === "process" ? "processed" : action === "submit" ? "submitted" : action === "approve" ? "approved" : "rejected"}.`);
      await Promise.all([
        client.invalidateQueries({ queryKey: ["payroll-periods"] }),
        client.invalidateQueries({ queryKey: ["payroll-runs"] }),
        client.invalidateQueries({ queryKey: ["payroll-dashboard"] }),
      ]);
    } catch (actionError) {
      setError(actionError instanceof Error ? actionError.message : `Payroll period could not be ${action}ed.`);
    }
  }

  async function createSalary(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    try {
      await apiRequest("/api/v1/payroll/salaries/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(salaryDraft),
      });
      setSalaryDraft({ employee: "", structure: "", basic_salary: "", effective_from: "", bank_name: "", account_holder: "", bank_account: "", payment_method: "bank" });
      setNotice("Salary record created.");
      await client.invalidateQueries({ queryKey: ["payroll-salaries"] });
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "Salary record could not be created.");
    }
  }

  async function saveLoan(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    try {
      await apiRequest("/api/v1/payroll/loans/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(loanDraft),
      });
      setLoanDraft({ employee: "", principal: "", monthly_repayment: "", start_date: "", reason: "" });
      setNotice("Loan registered.");
      await client.invalidateQueries({ queryKey: ["payroll-loans"] });
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "Loan could not be registered.");
    }
  }

  return (
    <section className="payroll-page">
      <div className="page-heading">
        <div><div className="eyebrow">FINANCE OPERATIONS</div><h1>Payroll</h1>
          <p className="page-subtitle">Tanzania payroll periods, statutory configuration, salaries, and employee loans.</p></div>
        {canManage && <span className="leave-config-note">Decimal payroll · tenant scoped</span>}
      </div>
      <nav className="leave-tabs" aria-label="Payroll sections">
        {([
          ["dashboard", "Overview", ShieldCheck],
          ["periods", "Periods & runs", WalletCards],
          ["salaries", "Salaries", Landmark],
          ["rules", "Statutory rules", ShieldCheck],
          ["loans", "Loans", Download],
        ] as const).filter(([id]) => canManage || id === "periods").map(([id, label, Icon]) => (
          <button key={id} type="button" className={tab === id ? "leave-tab is-active" : "leave-tab"} onClick={() => setTab(id)}>
            <Icon size={15} />{label}
          </button>
        ))}
      </nav>
      {(error || periodsQuery.error || runsQuery.error || salaryQuery.error || rulesQuery.error || loansQuery.error || dashboardQuery.error) && (
        <div className="employee-alert employee-alert-error" role="alert"><CircleAlert size={15} /> {error || "A payroll request failed."}</div>
      )}
      {notice && <p className="employee-alert employee-alert-success" role="status">{notice}</p>}

      {tab === "dashboard" && canManage && (
        <section className="payroll-dashboard">
          {([
            ["Gross payroll", dashboard.total_gross_payroll],
            ["Net payroll", dashboard.total_net_payroll],
            ["Employee deductions", dashboard.total_employee_deductions],
            ["Employer contributions", dashboard.total_employer_contributions],
            ["PAYE liability", dashboard.paye_liability],
            ["Pension liability", dashboard.pension_liability],
            ["SDL liability", dashboard.sdl_liability],
            ["WCF liability", dashboard.wcf_liability],
          ] as Array<[string, unknown]>).map(([label, value]) => <article className="employee-info-card payroll-metric" key={label}>
            <span>{label}</span><strong>{String(value ?? "0.00")}</strong>
          </article>)}
          <article className="employee-info-card payroll-status-card">
            <h2>Payroll period status</h2>
            <span>Pending approvals: {String(dashboard.pending_approvals ?? 0)}</span>
            {Array.isArray(dashboard.period_statuses) && dashboard.period_statuses.map((item) => isRecordValue(item) && (
              <div className="payroll-status-row" key={`${String(item.year)}-${String(item.month)}`}>
                <span>{String(item.year)}-{String(item.month).padStart(2, "0")}</span><strong>{text(item.status)}</strong>
              </div>
            ))}
          </article>
        </section>
      )}

      {tab === "periods" && (
        <div className="payroll-grid">
          {canManage && <section className="employee-form-card">
            <h2>Create payroll period</h2>
            <form className="payroll-form" onSubmit={createPeriod}>
              <label>Year<input type="number" required value={periodDraft.year} onChange={(event) => setPeriodDraft({ ...periodDraft, year: event.target.value })} /></label>
              <label>Month<select value={periodDraft.month} onChange={(event) => setPeriodDraft({ ...periodDraft, month: event.target.value })}>{Array.from({ length: 12 }, (_, index) => <option key={index + 1} value={index + 1}>{index + 1}</option>)}</select></label>
              <label>Payment date<input type="date" required value={periodDraft.payment_date} onChange={(event) => setPeriodDraft({ ...periodDraft, payment_date: event.target.value })} /></label>
              <label>Jurisdiction<select value={periodDraft.jurisdiction} onChange={(event) => setPeriodDraft({ ...periodDraft, jurisdiction: event.target.value })}><option value="tz_mainland">Tanzania Mainland</option><option value="zanzibar">Zanzibar</option></select></label>
              <button className="employee-primary-button" type="submit"><Plus size={14} /> Create period</button>
            </form>
          </section>}
          <section className="employee-table-card">
            <div className="employee-table-heading"><h2>Payroll periods</h2></div>
            <div className="employee-table-scroll"><table className="employee-table"><thead><tr><th>PERIOD</th><th>JURISDICTION</th><th>STATUS</th>{canManage && <th>ACTIONS</th>}</tr></thead>
              <tbody>{periodOptions.map((period) => <tr key={period.id}>
                <td>{String(period.year)}-{String(period.month).padStart(2, "0")}</td><td>{text(period.jurisdiction)}</td><td>{text(period.status)}</td>
                {canManage && <td>
                  {period.status === "draft" && <button className="employee-view-link" type="button" onClick={() => void periodAction(period, "process")}><Play size={13} /> Process</button>}
                  {period.status === "awaiting_approval" && <button className="employee-view-link" type="button" onClick={() => void periodAction(period, "submit")}>Submit</button>}
                  {period.status === "approved" && <button className="employee-view-link" type="button" onClick={() => void periodAction(period, "lock")}>Lock</button>}
                </td>}
              </tr>)}</tbody></table></div>
          </section>
          <section className="employee-table-card">
            <div className="employee-table-heading"><h2>Payroll runs</h2></div>
            <div className="employee-table-scroll"><table className="employee-table"><thead><tr><th>EMPLOYEE</th><th>GROSS</th><th>DEDUCTIONS</th><th>NET</th><th>STATUS</th><th /></tr></thead>
              <tbody>{(runsQuery.data ?? []).map((run) => <tr key={run.id}><td>{String(run.employee_name)}</td><td>{String(run.gross_salary)}</td><td>{String(run.employee_deductions)}</td><td>{String(run.net_salary)}</td><td>{text(run.status)}</td>
                <td>{roles.includes("Employee") || String(run.status) !== "locked" ? <a className="employee-view-link" href={`/api/v1/payroll/runs/${encodeURIComponent(run.id)}/payslip/`}>Payslip</a> : null}</td>
              </tr>)}</tbody></table></div>
          </section>
        </div>
      )}

      {tab === "salaries" && canManage && (
        <div className="payroll-grid">
          <section className="employee-form-card">
            <h2>Employee salary</h2>
            <form className="payroll-form" onSubmit={createSalary}>
              <label>Employee<select required value={salaryDraft.employee} onChange={(event) => setSalaryDraft({ ...salaryDraft, employee: event.target.value })}><option value="">Select employee</option>{(directoryQuery.data?.employees ?? []).map((employee) => <option key={employee.id} value={employee.id}>{String(employee.first_name)} {String(employee.last_name)}</option>)}</select></label>
              <label>Salary structure<select required value={salaryDraft.structure} onChange={(event) => setSalaryDraft({ ...salaryDraft, structure: event.target.value })}><option value="">Select structure</option>{(directoryQuery.data?.structures ?? []).map((item) => <option key={item.id} value={item.id}>{String(item.name)}</option>)}</select></label>
              <label>Basic salary<input type="number" step="0.01" required value={salaryDraft.basic_salary} onChange={(event) => setSalaryDraft({ ...salaryDraft, basic_salary: event.target.value })} /></label>
              <label>Effective from<input type="date" required value={salaryDraft.effective_from} onChange={(event) => setSalaryDraft({ ...salaryDraft, effective_from: event.target.value })} /></label>
              <label>Bank name<input value={salaryDraft.bank_name} onChange={(event) => setSalaryDraft({ ...salaryDraft, bank_name: event.target.value })} /></label>
              <label>Account holder<input value={salaryDraft.account_holder} onChange={(event) => setSalaryDraft({ ...salaryDraft, account_holder: event.target.value })} /></label>
              <label>Bank account<input value={salaryDraft.bank_account} onChange={(event) => setSalaryDraft({ ...salaryDraft, bank_account: event.target.value })} /></label>
              <label>Payment method<select value={salaryDraft.payment_method} onChange={(event) => setSalaryDraft({ ...salaryDraft, payment_method: event.target.value })}><option value="bank">Bank transfer</option><option value="cash">Cash</option><option value="mobile_money">Mobile money</option></select></label>
              <button className="employee-primary-button" type="submit"><Plus size={14} /> Save salary</button>
            </form>
          </section>
          <section className="employee-table-card">
            <div className="employee-table-heading"><h2>Salary records</h2></div>
            <div className="employee-table-scroll"><table className="employee-table"><thead><tr><th>EMPLOYEE</th><th>BASIC</th><th>CURRENCY</th><th>EFFECTIVE</th><th>METHOD</th></tr></thead>
              <tbody>{(salaryQuery.data ?? []).map((salary) => <tr key={salary.id}><td>{String(salary.employee_name)}</td><td>{String(salary.basic_salary)}</td><td>{String(salary.currency)}</td><td>{String(salary.effective_from)}</td><td>{text(salary.payment_method)}</td></tr>)}</tbody></table></div>
          </section>
        </div>
      )}

      {tab === "rules" && canManage && (
        <section className="employee-table-card">
          <div className="employee-table-heading"><h2>Statutory rule source register</h2></div>
          <div className="payroll-rule-warning">PAYE and statutory payroll approval require a verified rule with legal source and verification date. No statutory rates are preconfigured.</div>
          <div className="employee-table-scroll"><table className="employee-table"><thead><tr><th>RULE</th><th>TYPE</th><th>JURISDICTION</th><th>EFFECTIVE</th><th>SOURCE</th><th>STATUS</th></tr></thead>
            <tbody>{(rulesQuery.data ?? []).map((rule) => <tr key={rule.id}><td>{String(rule.name)}</td><td>{text(rule.rule_type)}</td><td>{text(rule.jurisdiction)}</td><td>{String(rule.effective_from)}–{String(rule.effective_to ?? "open")}</td><td>{String(rule.legal_source || "Not verified")}</td><td>{text(rule.status)}</td></tr>)}</tbody></table></div>
          <p className="payroll-rule-warning">Configure rules through the authenticated API until an organization-specific HR/legal review is complete.</p>
        </section>
      )}

      {tab === "loans" && canManage && (
        <div className="payroll-grid">
          <section className="employee-form-card">
            <h2>Register employee loan</h2>
            <form className="payroll-form" onSubmit={saveLoan}>
              <label>Employee<select required value={loanDraft.employee} onChange={(event) => setLoanDraft({ ...loanDraft, employee: event.target.value })}><option value="">Select employee</option>{(directoryQuery.data?.employees ?? []).map((employee) => <option key={employee.id} value={employee.id}>{String(employee.first_name)} {String(employee.last_name)}</option>)}</select></label>
              <label>Principal<input type="number" step="0.01" required value={loanDraft.principal} onChange={(event) => setLoanDraft({ ...loanDraft, principal: event.target.value })} /></label>
              <label>Monthly repayment<input type="number" step="0.01" required value={loanDraft.monthly_repayment} onChange={(event) => setLoanDraft({ ...loanDraft, monthly_repayment: event.target.value })} /></label>
              <label>Start date<input type="date" required value={loanDraft.start_date} onChange={(event) => setLoanDraft({ ...loanDraft, start_date: event.target.value })} /></label>
              <label className="is-wide">Reason<textarea required value={loanDraft.reason} onChange={(event) => setLoanDraft({ ...loanDraft, reason: event.target.value })} /></label>
              <button className="employee-primary-button" type="submit"><Plus size={14} /> Register loan</button>
            </form>
          </section>
          <section className="employee-table-card">
            <div className="employee-table-heading"><h2>Employee loans</h2></div>
            <div className="employee-table-scroll"><table className="employee-table"><thead><tr><th>EMPLOYEE</th><th>PRINCIPAL</th><th>OUTSTANDING</th><th>MONTHLY</th><th>STATUS</th><th /></tr></thead>
              <tbody>{(loansQuery.data ?? []).map((loan) => <tr key={loan.id}><td>{String(loan.employee)}</td><td>{String(loan.principal)}</td><td>{String(loan.outstanding)}</td><td>{String(loan.monthly_repayment)}</td><td>{text(loan.status)}</td>
                <td>{loan.status === "pending" && <button className="employee-view-link" type="button" onClick={async () => {
                  await apiRequest(`/api/v1/payroll/loans/${encodeURIComponent(loan.id)}/approve/`, { method: "POST" });
                  await client.invalidateQueries({ queryKey: ["payroll-loans"] });
                }}>Approve</button>}</td>
              </tr>)}</tbody></table></div>
          </section>
        </div>
      )}
    </section>
  );
}
