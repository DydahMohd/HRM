# Enterprise Reports & Analytics (Phase 12)

SmartHR centralizes reports from existing organization modules. Reports read current module records and do not create synthetic business events or duplicate module data. All requests require an authenticated active organization membership. Permission checks and tenant filters are enforced on the server; hiding a navigation item is only a usability aid.

## Report catalog and privacy

| Category | Source | Access / limits |
| --- | --- | --- |
| Workforce and organization | Employees, employee history, departments, branches, positions | Aggregate access; department managers see their own record and direct reports unless explicitly granted all-workforce access. |
| Employee details | Employee directory | Requires `reports.view_employee_details`; department managers remain team-scoped. |
| Attendance | Persisted attendance records | Organization or manager scope. Absenteeism is recorded `absent` rows divided by recorded eligible attendance rows. Missing rows are not inferred as absences. |
| Leave | Requests and append-only leave balance ledger | Usage divided by allocation/accrual/carry-forward credits in the selected range; null where the range has no credited days. |
| Payroll | Payroll runs and periods | Includes only `approved` or `locked` runs whose period is also `approved` or `locked`. No draft or calculated payroll is included. |
| Recruitment | Vacancies, applications, interviews, offers | Department managers are constrained by their reporting scope; broader access requires explicit permission. Time to hire is acceptance date minus vacancy publication date. |
| Performance | Assessments, objectives, KPIs, improvement plans | Only completed review aggregates are reported. Rating statistics require `reports.view_performance.ratings`; comments, feedback text and peer identities are excluded. |
| Training | Courses and enrollments | Completion uses approved/in-progress/completed/failed assignments as the denominator. Cost and effectiveness are returned as unavailable because the source data is not modeled. |
| ESS requests | Existing ESS requests and events | Aggregate request counts only; employee-submitted content is not exported. |

Date filters accept ISO `from` and `to` values, default to the current month, cannot end in the future, and are limited to five years. Optional organization-owned department, branch, position, employee, manager, payroll period, leave type, vacancy and performance cycle IDs are validated against the active organization. Training category is a text filter. Employee list pages are limited to 100 records; generated exports are bounded and CSV cells beginning with spreadsheet formula operators are escaped.

## API

Base path is `/api/v1/reports/`.

| Method | Path | Permission |
| --- | --- | --- |
| GET | `categories/` | Returns categories the active membership may access. |
| GET | `dashboard/` | `reports.view_dashboard`; dashboard summaries are limited to individually authorized categories. |
| GET | `{category}/` | Category-specific `reports.view_*` permission. |
| GET | `{category}/export/?format=csv\|xlsx` | Category permission and `reports.export`. Export actions are audited without recording report content. |
| POST | `custom/run/` | `reports.create_custom` plus category permission; fields are selected from a server-side allowlist; no arbitrary SQL or expressions. |
| GET, POST, DELETE | `saved/` | `reports.create_custom`; saved configurations belong to their creator and organization. DELETE supplies `?id=`. |
| POST | `saved/{uuid}/run/` | Owner and current category permission. |
| GET, POST, DELETE | `schedules/` | `reports.manage_schedules`; DELETE supplies `?id=`. Recipients must be active same-organization members with category permission. |
| GET | `schedules/{uuid}/runs/` | Schedule owner or recipient, plus current category permission. |

Scheduled results are retained for in-app retrieval. No email is sent. Configure the deployment scheduler to run `python backend/manage.py process_report_schedules` regularly. A unique schedule/run timestamp prevents duplicate processing. Access is rechecked at generation and retrieval time; a schedule is disabled when its owner's membership or category permission is revoked.

## Permissions

The Phase 12 permission migration seeds report-specific permissions for HR administrators/officers, department managers, finance/payroll roles, authorized approvers, and an Executive role. The `Super Administrator` role receives no report permissions by default. Department manager reports use the same employee queryset scope as module reports. Sensitive performance ratings and demographic workforce breakdowns require separate permissions.

## Known data limits

- Attendance cannot estimate unrecorded scheduled shifts; its denominator is persisted eligible rows.
- Historical headcount uses dated employee status history where available and current employee status otherwise; missing history is excluded from historical active counts.
- Leave utilization is a period ledger ratio, not a remaining-balance ratio.
- Training cost and outcome effectiveness are not calculable until source models capture those measures.
- Report PDFs are not generated. Tabular exports are CSV and XLSX; this repository has no general-purpose PDF report renderer.
- Scheduled CSV results are stored as text and XLSX as a hex-encoded workbook in the in-app run record. Apply normal organization retention and database backup policies.
