import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Download, FileSpreadsheet, FileText } from "lucide-react";
import { useAuth } from "../auth/AuthContext";

type ReportCategory = { key: string; label: string };
type ReportData = { meta: { title: string; period: { from: string; to: string }; quality_notes?: string[] }; metrics: Record<string, unknown>; series: Array<Record<string, unknown>>; results: Array<Record<string, unknown>> };
const CUSTOM_FIELDS: Record<string, string[]> = {
  employees: ["employee_number", "name", "department", "branch", "position", "status", "employment_type", "hire_date"],
  attendance: ["attendance_date", "status", "department", "branch", "late_minutes", "overtime_minutes"],
  leave: ["leave_type", "status", "start_date", "end_date", "days", "department"],
  payroll: ["year", "month", "department"],
  recruitment: ["vacancy", "status", "applied_at", "department"],
  performance: ["cycle", "status", "department", "rating"],
  training: ["course", "category", "status", "progress", "due_date"],
};
const asLabel = (value: string) => value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
export function numericSeriesKeys(series: Array<Record<string, unknown>>) {
  return series.length ? Object.keys(series[0]).filter((key) => key !== "period" && key !== "cycle" && series.some((row) => typeof row[key] === "number")) : [];
}

export function ReportsPage() {
  const { apiRequest, apiFileRequest } = useAuth();
  const request = <T,>(path: string, init?: RequestInit) => apiRequest(path, init) as Promise<T>;
  const [category, setCategory] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [exportError, setExportError] = useState("");
  const [customFields, setCustomFields] = useState<string[]>([]);
  const [customRows, setCustomRows] = useState<Array<Record<string, unknown>> | null>(null);
  const [customName, setCustomName] = useState("");
  const [scheduleFrequency, setScheduleFrequency] = useState("weekly");
  const [workflowMessage, setWorkflowMessage] = useState("");
  const { session } = useAuth();
  const canBuildCustom = session?.user.roles.some((role) => ["HR Administrator", "HR Officer", "Department Manager"].includes(role)) ?? false;
  const canSchedule = session?.user.roles.some((role) => ["HR Administrator", "HR Officer"].includes(role)) ?? false;
  const params = useMemo(() => new URLSearchParams({ ...(from ? { from } : {}), ...(to ? { to } : {}) }).toString(), [from, to]);
  const categories = useQuery({ queryKey: ["report-categories"], queryFn: ({ signal }) => request<ReportCategory[]>("/api/v1/reports/categories/", { signal }) });
  const activeCategory = category || categories.data?.[0]?.key || "";
  const dashboard = useQuery({ queryKey: ["reports-dashboard", params], queryFn: ({ signal }) => request<{ kpis: Record<string, unknown>; reports: Record<string, ReportData> }>(`/api/v1/reports/dashboard/${params ? `?${params}` : ""}`, { signal }), enabled: categories.isSuccess });
  const report = useQuery({ queryKey: ["report", activeCategory, params], queryFn: ({ signal }) => request<ReportData>(`/api/v1/reports/${activeCategory}/${params ? `?${params}` : ""}`, { signal }), enabled: Boolean(activeCategory) });
  useEffect(() => { setCustomFields([]); setCustomRows(null); }, [activeCategory]);

  async function download(format: "csv" | "xlsx") {
    setExportError("");
    try {
      const blob = await apiFileRequest(`/api/v1/reports/${activeCategory}/export/?${new URLSearchParams({ ...(from ? { from } : {}), ...(to ? { to } : {}), format })}`);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `smarthr-${activeCategory}.${format}`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (error) { setExportError(error instanceof Error ? error.message : "Could not export this report."); }
  }

  const configuration = { category: activeCategory, fields: customFields, filters: { ...(from ? { from } : {}), ...(to ? { to } : {}) } };
  async function runCustom() {
    setWorkflowMessage("");
    try {
      const result = await request<{ results: Array<Record<string, unknown>> }>("/api/v1/reports/custom/run/", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(configuration) });
      setCustomRows(result.results);
    } catch (error) { setWorkflowMessage(error instanceof Error ? error.message : "Custom report could not run."); }
  }
  async function saveCustom() {
    setWorkflowMessage("");
    try {
      await apiRequest("/api/v1/reports/saved/", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: customName, configuration }) });
      setWorkflowMessage("Custom report saved.");
    } catch (error) { setWorkflowMessage(error instanceof Error ? error.message : "Could not save this report."); }
  }
  async function scheduleReport() {
    setWorkflowMessage("");
    try {
      await apiRequest("/api/v1/reports/schedules/", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: customName || `${asLabel(activeCategory)} schedule`, category: activeCategory, filters: configuration.filters, frequency: scheduleFrequency, output_format: "csv", recipients: [] }) });
      setWorkflowMessage("Scheduled. Generated results will be available in report run history.");
    } catch (error) { setWorkflowMessage(error instanceof Error ? error.message : "Could not schedule this report."); }
  }

  if (categories.isLoading) return <main className="reports-page"><div className="employee-state">Loading analytics…</div></main>;
  if (categories.isError) return <main className="reports-page"><div className="employee-state">Reports are unavailable for this account.</div></main>;
  if (!categories.data?.length) return <main className="reports-page"><div className="employee-state">No report categories are available for your permissions.</div></main>;
  const metrics = report.data?.metrics ?? {};
  const rows = report.data?.results ?? [];
  const series = report.data?.series ?? [];
  const seriesKeys = numericSeriesKeys(series);
  const chartData = series.map((row) => ({ ...row, label: String(row.period ?? row.cycle ?? "") }));
  return <main className="reports-page">
    <div className="page-heading"><div><span className="eyebrow">PEOPLE ANALYTICS</span><h1>Reports &amp; Analytics</h1><p>Explore organization data using the permissions assigned to your role.</p></div></div>
    <section className="report-filter-card" aria-label="Report filters">
      <label>Report<select aria-label="Report category" value={activeCategory} onChange={(event) => setCategory(event.target.value)}>{categories.data.map((item) => <option key={item.key} value={item.key}>{item.label}</option>)}</select></label>
      <label>From<input aria-label="From date" type="date" value={from} onChange={(event) => setFrom(event.target.value)} /></label>
      <label>To<input aria-label="To date" type="date" value={to} onChange={(event) => setTo(event.target.value)} /></label>
      <div className="report-export-actions"><button type="button" onClick={() => void download("csv")}><FileText size={15} /> CSV</button><button type="button" onClick={() => void download("xlsx")}><FileSpreadsheet size={15} /> XLSX</button></div>
    </section>
    {exportError && <p role="alert" className="form-error">{exportError}</p>}
    <section className="report-kpi-grid" aria-label="Analytics summary">{Object.entries(dashboard.data?.kpis ?? {}).map(([key, value]) => <article className="report-kpi" key={key}><span>{asLabel(key)}</span><strong>{value == null ? "—" : String(value)}</strong></article>)}</section>
    {dashboard.isError && <p className="employee-state">Some dashboard summaries are unavailable. You can still open an authorized report below.</p>}
    <section className="report-chart-card"><div className="section-heading"><div><h2>{report.data?.meta.title ?? "Report"}</h2><span>{report.data?.meta.period.from} – {report.data?.meta.period.to}</span></div><Download size={17} aria-hidden="true" /></div>
      {report.isLoading ? <div className="employee-state">Loading report…</div> : report.isError ? <div role="alert" className="employee-state">This report could not be loaded.</div> : series.length && seriesKeys.length ? <div className="report-chart"><ResponsiveContainer width="100%" height="100%"><BarChart data={chartData}><CartesianGrid strokeDasharray="3 3" vertical={false} /><XAxis dataKey="label" /><YAxis /><Tooltip /><Bar dataKey={seriesKeys[0]} name={asLabel(seriesKeys[0])} fill="#16836d" radius={[4, 4, 0, 0]} /></BarChart></ResponsiveContainer></div> : <p className="employee-state">No numeric time series is available for this report and period.</p>}
    </section>
    {!!report.data?.meta.quality_notes?.length && <section className="report-quality"><strong>Metric notes</strong><ul>{report.data.meta.quality_notes.map((note) => <li key={note}>{note}</li>)}</ul></section>}
    {canBuildCustom && CUSTOM_FIELDS[activeCategory] && <section className="report-chart-card"><div className="section-heading"><h2>Build a custom report</h2></div><p>Select columns from the server-approved field list.</p><div className="report-custom-fields">{CUSTOM_FIELDS[activeCategory].map((field) => <label key={field}><input type="checkbox" checked={customFields.includes(field)} onChange={(event) => setCustomFields((current) => event.target.checked ? [...current, field] : current.filter((item) => item !== field))} />{asLabel(field)}</label>)}</div><div className="report-custom-actions"><input aria-label="Custom report name" placeholder="Report name" value={customName} onChange={(event) => setCustomName(event.target.value)} /><button type="button" disabled={!customFields.length} onClick={() => void runCustom()}>Run custom report</button><button type="button" disabled={!customFields.length || !customName.trim()} onClick={() => void saveCustom()}>Save report</button>{canSchedule && <><select aria-label="Schedule frequency" value={scheduleFrequency} onChange={(event) => setScheduleFrequency(event.target.value)}><option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option><option value="quarterly">Quarterly</option></select><button type="button" onClick={() => void scheduleReport()}>Schedule report</button></>}</div>{workflowMessage && <p role="status">{workflowMessage}</p>}{customRows && <div className="employee-table-scroll"><table><thead><tr>{Object.keys(customRows[0] ?? {}).map((key) => <th key={key}>{asLabel(key)}</th>)}</tr></thead><tbody>{customRows.map((row, index) => <tr key={index}>{Object.values(row).map((value, cell) => <td key={cell}>{value == null ? "—" : String(value)}</td>)}</tr>)}</tbody></table>{!customRows.length && <p>No rows match this custom report.</p>}</div>}</section>}
    <section className="report-table-card"><div className="section-heading"><h2>Report details</h2><span>{rows.length} rows</span></div>{report.isLoading ? <div className="employee-state">Loading report data…</div> : rows.length ? <div className="employee-table-scroll"><table><thead><tr>{Object.keys(rows[0]).map((key) => <th key={key}>{asLabel(key)}</th>)}</tr></thead><tbody>{rows.map((row, index) => <tr key={index}>{Object.values(row).map((value, cell) => <td key={cell}>{value == null ? "—" : typeof value === "object" ? JSON.stringify(value) : String(value)}</td>)}</tr>)}</tbody></table></div> : <div className="employee-state">No report rows match these filters.</div>}</section>
    {!!Object.keys(metrics).length && <details className="report-metrics"><summary>Metric definitions and values</summary><dl>{Object.entries(metrics).map(([key, value]) => <div key={key}><dt>{asLabel(key)}</dt><dd>{value == null ? "Not available" : String(value)}</dd></div>)}</dl></details>}
  </main>;
}
