# SmartHR API (v1)

Base path: `/api/v1/`. JSON is used for request and response bodies. Authenticated requests send `Authorization: Bearer <access-token>`. Every protected request is scoped to the organization claim in the signed token and must still have an active membership in that organization.

Central enterprise analytics endpoints, filters, export permissions and metric definitions are documented in [Reports & Analytics](reports-analytics.md).

## Authentication

| Method | Path | Access | Purpose |
|---|---|---|---|
| `GET` | `/auth/csrf/` | Public | Set the CSRF cookie and return a CSRF token for cookie-changing requests. |
| `POST` | `/auth/login/` | Public, throttled | Accept `email`, `password`, and optional `organization_slug`; return a short-lived access token and set an HttpOnly refresh cookie. |
| `POST` | `/auth/refresh/` | Public, CSRF protected | Rotate the refresh cookie and return a new access token. Refresh is rejected if the user or membership is no longer active. |
| `POST` | `/auth/logout/` | Public, CSRF protected | Blacklist the refresh token and clear its cookie. |
| `POST` | `/auth/password-reset/` | Public, throttled, CSRF protected | Accept `email`; always return the same response whether or not an account exists. |
| `POST` | `/auth/password-reset/confirm/` | Public, throttled, CSRF protected | Accept `uid`, `token`, and `new_password`; enforce configured password validators and revoke outstanding refresh tokens. |

Include `X-CSRFToken` on login, refresh, logout, and password reset requests. Obtain its value from `/auth/csrf/`. The refresh credential is never returned in JSON or placed in browser storage.

## Dashboard

`GET /dashboard/summary/?period=week|month|quarter` requires `dashboard.view`.

Response fields: `asOf`, `metrics` (`totalEmployees`, `activeEmployees`, `employeesOnLeave`, `newHires`), `workforceTrend`, `departmentDistribution`, and `recentHires`. All counts are ORM aggregates scoped to the token organization. Historical trend values require employment contract records; no contract is fabricated for an employee. Recent-hire names are returned only to users with all-employee or direct-team read permission.

## Employees

| Method | Path | Permission | Purpose |
|---|---|---|---|
| `GET` | `/employees/` | Employee read permission | Paginated directory; supports `search`, `department=<uuid>`, `status=<choice>` (also `employment_status`), `employment_type`, `hire_date_from`, `hire_date_to`, `page`, `page_size` (maximum 100), and `ordering`. Search includes employee number, names, department, position, and authorized contact values. |
| `POST` | `/employees/` | `employee.write` | Register an employee. Organization is taken from the authenticated membership, never from request data. Initial status is recorded in history; terminal statuses are only allowed through the dated status endpoint after registration. |
| `GET` | `/employees/{uuid}/` | Employee read permission | View profile details. Sensitive personal fields, compensation, contracts, and documents are each serialized only when the caller has the corresponding permission. |
| `PUT`, `PATCH` | `/employees/{uuid}/` | `employee.write` | Update validated employee fields and same-organization relationships. Optional contact/address/emergency-contact arrays replace the corresponding current data. Department, position, or compensation changes require a reason and create history. |
| `POST` | `/employees/{uuid}/deactivate/` | `employee.deactivate` | Mark an employee inactive without deleting history. |
| `POST` | `/employees/{uuid}/status/` | `employee.status.manage` | Record a status with `effective_date` and required `reason`; future dates are rejected and each transition is retained in history. |
| `GET` | `/employees/{uuid}/history/` | `employee.history.read` | Read immutable employment change events. Compensation values and reasons are hidden without `employee.compensation.manage`. |
| `GET`, `POST` | `/employees/{uuid}/photo/` | Employee read permission / `employee.photo.manage` | Authenticated photo retrieval or validated upload (JPEG, PNG, WebP; maximum 5 MB). |
| `GET`, `POST` | `/employees/{uuid}/documents/` | `employee.documents.read` / `employee.documents.manage` | List or upload private employment documents (PDF, JPEG, PNG, WebP; maximum 10 MB). Uploads may be associated with an employee contract. |
| `GET` | `/employees/{uuid}/documents/{document_uuid}/download/` | `employee.documents.read` or `.documents.manage` | Authenticated private download; files are not served from a public media URL. |
| `DELETE` | `/employees/{uuid}/documents/{document_uuid}/` | `employee.documents.manage` | Delete a document record and its stored file, with an audit event. |
| `GET`, `POST` | `/employees/{uuid}/contracts/` | `employee.contracts.read` / `employee.contracts.manage` | List or create contracts; overlapping active contract periods are rejected. |
| `POST` | `/employees/{uuid}/contracts/{contract_uuid}/renew/` | `employee.contracts.manage` | Create a linked renewal while retaining the prior contract and recording history. |
| `GET` | `/employees/contract-expirations/?days=30` | `employee.contracts.read` or `.contracts.manage` | List active contracts expiring within 1–365 days, scoped to the caller's employee access. |
| `GET` | `/employee-notifications/` | Contract read permission | List contract expiry notifications for the caller's authorized employee scope. |
| `POST` | `/employee-notifications/{notification_uuid}/read/` | Contract read permission | Mark an in-scope notification read. |

Responses are paginated with 25 items by default (maximum 100). A record outside the active tenant or a manager's/self-service scope returns `404`. The web UI exports CSV by requesting every authorized directory page and does not bypass API scoping.

Employee files are stored under `PRIVATE_UPLOAD_ROOT` (default `backend/private_uploads`) and served only through authenticated API endpoints. Files are size-limited, signature-checked, and images are decoded/re-encoded before storage. Production deployments still need malware scanning, private storage ACLs, encrypted backups, retention rules, and a scheduled daily run of `python backend/manage.py notify_expiring_contracts` (notice windows default to 30, 7, and 1 day).

## Organization and workforce structure

All organization-structure endpoints are scoped to the active organization claim and return paginated results (25 by default, maximum 100). List endpoints support `search`, `ordering`, and `page_size`; structure lists also support `status`, and positions support a `department=<uuid>` filter.

| Method | Path | Permission | Purpose |
|---|---|---|---|
| `GET`, `PATCH` | `/organization/` | `department.read` or `organization.manage` / `organization.manage` | Read or update the current organization profile: logo URL, registration/TIN, contact/address, website, country, currency, status, and time zone. Time zone is persisted in the existing `OrganizationSettings` record. Registration and tax identifiers are returned only to organization administrators. |
| `GET` | `/organization-chart/` | `department.read` | Return departments, parent hierarchy, department managers, position reporting lines, and employee counts. Employee names/reporting links are included only for users with `employee.read.all`. |
| `GET`, `POST` | `/departments/` | `department.read` / `department.manage` | List or create departments with code, description, status, parent, manager and employee count. |
| `GET`, `PATCH` | `/departments/{uuid}/` | `department.read` / `department.manage` | Retrieve or update a department. Parent hierarchy cycles are rejected. |
| `GET`, `POST` | `/positions/` | `department.read` / `department.manage` | List or create positions with department, description, qualifications, responsibilities, grade, reporting position, and status. |
| `GET`, `PATCH` | `/positions/{uuid}/` | `department.read` / `department.manage` | Retrieve or update a position. Circular position reporting is rejected. |
| `GET`, `POST` | `/job-grades/` | `department.read` / `department.manage` | List or create grade code/name/description/status and optional salary references. Salary fields are visible and writable only with `employee.compensation.manage`; minimum/maximum values are validated. |
| `GET`, `PATCH` | `/job-grades/{uuid}/` | `department.read` / `department.manage` | Retrieve or update a job grade. |
| `GET`, `POST` | `/branches/` | `department.read` / `department.manage` | List or create branches with contact fields and manager. |
| `GET`, `PATCH` | `/branches/{uuid}/` | `department.read` / `department.manage` | Retrieve or update branch details and status. |
| `GET`, `POST` | `/work-locations/` | `department.read` / `department.manage` | List or create office, branch, remote, and hybrid locations. Branch locations must reference a branch in the same organization. |
| `GET`, `PATCH` | `/work-locations/{uuid}/` | `department.read` / `department.manage` | Retrieve or update a work location. |
| `PATCH` | `/employees/{uuid}/` | `employee.write` | Update department, position, reporting manager, branch, and work location alongside the existing employee fields. Organizational assignment changes require a reason and create dated `EmployeeHistory` records; manager cycles and cross-organization references are rejected. |
| `GET` | `/employees/{uuid}/history/` | `employee.history.read` | Read effective-dated employee assignment changes with actor and reason. |

`HR Officer` has `department.manage` for day-to-day workforce structure management, but does not receive salary-reference or organization-profile administrator permissions. `Super Administrator` and `HR Administrator` can manage the organization profile and view salary references. `Department Manager` and other read-only roles cannot create or update structure.

## Attendance

Attendance data is always scoped to the organization in the authenticated membership. Read endpoints additionally restrict employees to the caller's own profile, direct reports, or all employees according to attendance permissions. Clock actions accept no client-supplied timestamp: the server records the instant and converts it to the organization's IANA time zone from `OrganizationSettings`. Stored timestamps are aware datetimes; attendance dates are organization-local dates.

| Method | Path | Permission | Purpose |
|---|---|---|---|
| `GET` | `/attendance/dashboard/?period=week|month|quarter` | `attendance.read.all` or `.read.team` | Return database-derived daily metrics, clock-in trends, department/branch breakdowns, and recent clock-in activity for the caller's authorized employee scope. |
| `GET` | `/attendance/today/` | Self attendance read, all attendance read, or `attendance.clock` | Return the caller's current/open attendance record, or today's derived status when no record exists. |
| `POST` | `/attendance/clock-in/` | `attendance.clock` | Start the caller's attendance record using server time. Duplicate daily clock-ins and a prior unfinished attendance record are rejected. |
| `POST` | `/attendance/clock-out/` | `attendance.clock` | Complete the caller's open attendance record. An active break must first be ended. Overnight records remain attached to their organization-local start date. |
| `POST` | `/attendance/break-start/`, `/attendance/break-end/` | `attendance.clock` | Start/end one break at a time; invalid order and non-advancing timestamps are rejected. |
| `GET` | `/attendance/records/` | Attendance self/team/all read | Paginated attendance history. Supports `from`, `to`, `employee`, `department`, `branch`, `status`, `search`, and `ordering`; `page_size` is capped at 100. |
| `GET` | `/attendance/reports/` | Attendance self/team/all read | Read-only report view with the same filters and permissions as attendance records. The frontend CSV export requests all authorized pages; it does not bypass API scoping. |
| `GET` | `/attendance/daily-status/?date=YYYY-MM-DD` | Attendance self/team/all read | Paginated daily status including employees with no attendance record. Missing attendance is marked `is_derived: true` and is never persisted as a fabricated record. Supports employee, department, and branch filters. |
| `GET`, `POST`, `PATCH` | `/attendance/shifts/`, `/attendance/shifts/{uuid}/` | `attendance.manage` (read access also allows all-attendance readers) | Configure day, night, rotating, or flexible shifts, times, workdays, grace period, breaks, and active status. Start/end times that match are invalid; end times earlier than start represent overnight schedules. |
| `GET`, `POST`, `PATCH` | `/attendance/shift-assignments/`, `/attendance/shift-assignments/{uuid}/` | `attendance.manage` | Assign an employee to a shift with effective dates. Employee and shift relationships must belong to the same organization; overlapping assignments are rejected. Assignment identity and start date are immutable; `effective_to` can close an assignment while retaining its history. |
| `GET`, `POST`, `PUT`, `PATCH` | `/attendance/holidays/`, `/attendance/holidays/{uuid}/` | `attendance.manage` (read access also allows all-attendance readers) | Configure dated/annually recurring holidays and optional same-organization branch applicability. Holiday statuses are derived when no actual attendance record exists. |
| `GET`, `PATCH` | `/attendance/policy/` | `attendance.read.all` or `attendance.manage` / `attendance.manage` | Read/update organization working hours, working days, default shift, grace period, minimum hours, and overtime threshold. The response includes the organization time zone. |
| `GET`, `POST` | `/attendance/corrections/` | Attendance read permission / `attendance.correction.create` | Employees submit their own correction request with a reason and timezone-offset clock timestamps. Only one pending correction per employee and attendance date is allowed. |
| `POST` | `/attendance/corrections/{uuid}/approve/`, `/attendance/corrections/{uuid}/reject/` | `attendance.correction.approve` | Review an in-scope pending request with a required reason. Approval creates or updates an attendance record and a separate immutable revision snapshot with reviewer attribution; rejection retains the request without changing attendance. |
| `GET` | `/attendance/revisions/` | Attendance self/team/all read | View retained correction revisions for the caller's authorized employee scope. |

Attendance record statuses include `present`, `absent`, `late`, `half_day`, `on_leave`, `holiday`, `weekend`, `remote_work`, and `incomplete`. Clocked work is `incomplete` until clock-out; completed work is half-day below the policy minimum, otherwise remote work takes precedence for remote/hybrid locations, then late/present is determined using the configured grace period. Absent, holiday, weekend, and on-leave statuses without a source record are derived for daily status only. Breaks are deducted from elapsed UTC time; overtime is the net time above the organization threshold. Overnight shifts use the next local date for their end time, including daylight-saving transitions.

Permissions seeded by the attendance permission migration:

| Role | Attendance access |
|---|---|
| Super Administrator, HR Administrator, HR Officer | Organization attendance, clocking, corrections, shifts, assignments, holidays, and policy management |
| Department Manager | Own and direct-report attendance; own clocking/corrections; correction review |
| Employee | Own attendance, clocking, and correction submission |

Approved leave is integrated with attendance summaries; leave dates are derived from approved requests and do not create fabricated attendance records. Salary data is not part of attendance responses. Invalid organization time zones return a validation error rather than falling back to UTC.

## Leave management

Leave balances, policies, approvals, notifications, and files are scoped to the authenticated organization. Request and balance lists are paginated (25 by default, maximum 100). Employees see their own records; managers see their direct reports and assigned approvals; HR users see only the access granted by their role.

| Method | Path | Permission | Purpose |
|---|---|---|---|
| `GET`, `POST`, `PATCH` | `/leave/types/`, `/leave/types/{uuid}/` | Read: `leave.read.all`, `leave.manage`, or `leave.apply`; write: `leave.manage` | Configure paid/unpaid leave, entitlements, accrual, carry-forward, eligibility, supporting documents, half days, and active status. All values are organization policy; statutory entitlements are not pre-populated. |
| `GET`, `PATCH` | `/leave/policy/` | `leave.read.all` or `leave.manage` / `leave.manage` | Configure leave-year boundaries, explicit self-approval policy, upcoming-leave notices, low-balance notices, and calendar privacy. |
| `GET`, `POST`, `PATCH` | `/leave/workflow-steps/`, `/leave/workflow-steps/{uuid}/` | `leave.workflow.manage` | Configure ordered manager, organization-role, or named-employee approval steps, globally or for a specific leave type. |
| `GET`, `POST` | `/leave/requests/` | Read: `leave.read.self`, `.read.team`, or `.read.all`; create: `leave.apply` | Read scoped request history with `status`, `employee`, `department`, `branch`, `leave_type`, `from`, `to`, `search`, and ordering filters. Create a request with dates, reason, optional half-day period, and optional required document. Server-side working-day calculation applies shifts, work schedules, weekends, holidays, and eligibility. |
| `GET` | `/leave/requests/{uuid}/` | Leave read permission and employee scope | Retrieve a request and its approval steps/events. Requests outside the caller's tenant or self/team scope are not exposed. |
| `POST` | `/leave/requests/{uuid}/approve/`, `/reject/`, `/request-clarification/` | `leave.approve.team` or `leave.approve.all` | Review the current approval step with required comments. Decisions are recorded as approval events; final approval posts usage to the leave ledger. |
| `POST` | `/leave/requests/{uuid}/delegate/` | `leave.approve.team` or `leave.approve.all` | Delegate the current step to another active organization member who has an approval permission. Provide `delegate_to` (user UUID) and a required `reason`; the new assignee, actor, previous assignee, and reason are retained. Self-approval remains blocked unless the organization policy explicitly allows it. |
| `POST` | `/leave/requests/{uuid}/respond/`, `/cancel/` | Leave read or apply permission; operation restricted to the applicant | Respond to a clarification or cancel an eligible pending request. A rejection or cancellation does not consume leave balance. |
| `GET` | `/leave/requests/{uuid}/document/` | Leave read permission and employee scope | Download a private supporting document through the authenticated API; no public file URL is returned. |
| `GET` | `/leave/approvals/` | `leave.approve.team` or `leave.approve.all` | Paginated current-step inbox, filtered to the caller's assigned or role-authorized approvals. |
| `GET` | `/leave/approver-delegates/` | `leave.approve.team` or `leave.approve.all` | Paginated list of active organization members with approval permissions, for authorized delegation. |
| `GET` | `/leave/balances/` | Leave read permission | Ledger-derived entitlement, accrued, used, pending, carried-forward, adjustment, and remaining balances. Supports `employee` and `leave_type` filters. A balance read may idempotently create due accrual ledger entries. |
| `GET` | `/leave/ledger/` | Leave read permission and employee scope | Read append-only allocation, accrual, carry-forward, usage, adjustment, and termination entries; supports `employee`, `leave_type`, and ordering filters. |
| `POST` | `/leave/balances/adjustments/` | `leave.balance.adjust` | Record a non-zero, reasoned, actor-attributed balance adjustment; balances are never directly overwritten. |
| `GET` | `/leave/calendar/?start=YYYY-MM-DD&end=YYYY-MM-DD` | Leave read permission and employee scope | Return approved leave only, for a range of at most 94 days. Optional `department` and `branch` UUID filters support manager and HR schedules. Leave type names are hidden unless the employee is viewing their own leave or organization privacy policy permits them. |
| `GET` | `/leave/dashboard/` | `leave.dashboard.view` | Return database-derived current, pending, approved/rejected, utilization, department, and upcoming-leave metrics within the caller's authorized employee scope. |
| `GET`, `POST` | `/leave/reports/` | Leave read permission and employee scope | Paginated leave history with the request filters above; the frontend CSV export follows the same scoped API pages. |
| `GET`, `POST` | `/leave/notifications/`, `/leave/notifications/{uuid}/read/` | Leave read permission; notifications are always limited to the caller | List and mark the caller's in-app notifications read. |

Paid balances are derived from immutable, uniquely keyed ledger entries. Annual allocation, monthly accrual, pro-rata accrual, and carry-forward are configurable per leave type; repeated scheduled runs are idempotent. Run `python backend/manage.py process_leave_jobs` daily to accrue balances and create upcoming/low-balance notifications; use `--as-of YYYY-MM-DD` for a controlled date and `--organization <uuid>` to limit processing. The command uses each organization's configured time zone when no explicit date is supplied.

Default leave categories can be created with `python backend/manage.py seed_leave_types`; seeded categories have zero entitlement and do not encode statutory advice. Tanzanian statutory leave entitlements and eligibility should be verified against current official legislation and approved by qualified local HR/legal reviewers before configuring production values. Notifications are in-app only; email delivery is not configured.

## Payroll

Payroll runs are tenant-scoped and use `Decimal` amounts. Employee salary and bank data require payroll salary/manage/read permissions. Employees can only retrieve their own payroll runs and payslips. No statutory payroll rate is seeded: statutory rules remain `unverified` unless an administrator records a legal source and verification date and explicitly marks the rule verified.

| Method | Path | Permission | Purpose |
|---|---|---|---|
| `GET`, `POST`, `PATCH` | `/payroll/salary-structures/`, `/payroll/salaries/`, `/payroll/salary-revisions/` | `payroll.salary.manage` / read permissions | Configure salary structures and effective-dated employee salary revisions, including confidential bank details and payment method. |
| `GET`, `POST`, `PATCH` | `/payroll/allowance-types/`, `/payroll/allowances/`, `/payroll/deduction-types/`, `/payroll/deductions/` | `payroll.manage` | Configure fixed/percentage taxable or pensionable allowances and authorized employee deductions. |
| `GET`, `POST`, `PATCH` | `/payroll/statutory-rules/` | `payroll.manage` | Maintain effective-dated PAYE, NSSF, PSSSF, SDL, and WCF rules with jurisdiction, JSON configuration, legal source, and verification date. Verified activation requires source and verification date. |
| `GET`, `POST`, `PATCH` | `/payroll/periods/` | `payroll.read.all`, `payroll.read.self`, or manage/process | Create and track payroll periods for Tanzania Mainland or Zanzibar. |
| `POST` | `/payroll/periods/{uuid}/process/` | `payroll.process` | Transactionally create or recalculate eligible employee runs once per employee and period. Approved overtime and unpaid leave or absence are integrated; disputed attendance is not deducted. |
| `POST` | `/payroll/periods/{uuid}/submit/`, `/approve/`, `/reject/`, `/lock/` | `payroll.approve` / `payroll.lock` | Maker-checker approval stages retain comments and actors. The maker cannot approve their own payroll unless explicitly allowed. Locking finalizes an approved period and prevents recalculation. |
| `GET` | `/payroll/runs/` | `payroll.read.all` or self scope | Paginated payroll runs with gross/net totals, PAYE, pensions, statutory employer contributions, and component breakdowns. |
| `GET` | `/payroll/runs/{uuid}/payslip/` | `payroll.read.all` or employee self | Download a private PDF payslip containing organization, employee, period, basic/gross/net salary, deductions, components, and employer contributions separately. |
| `GET`, `POST`, `PATCH` | `/payroll/loans/`, `/payroll/loans/{uuid}/approve/`, `/payroll/loans/{uuid}/repay/` | `payroll.manage` | Register, approve, and repay loans while retaining repayment history. Payroll deductions are limited to a configurable 40% gross-salary guard and loan outstanding balance. |
| `GET`, `PATCH` | `/payroll/payments/` | `payroll.manage` | Review payment schedule and reconciliation records. The system prepares payment schedules but does not claim bank transfer completion without external bank integration. |
| `GET` | `/payroll/periods/{uuid}/bank_export/` | `payroll.manage` or `payroll.read.all` | Download a CSV bank payment schedule with payment references and current status. |
| `GET` | `/payroll/reports/?period=<uuid>&department=<uuid>` | `payroll.read.all` or `payroll.salary.read` | Download payroll report CSV; department and payroll-period filters are organization-scoped. |
| `GET` | `/payroll/dashboard/` | `payroll.dashboard.view` or `payroll.read.all` | Return real gross/net payroll, deductions, employer liability, PAYE, pension, SDL, WCF, pending approvals, and period statuses. |

Tanzania statutory sources must be verified by the organization before activation. This implementation does not claim TRA, NSSF, PSSSF, SDL, WCF, or Zanzibar rates as verified. Product rules for a jurisdiction must include an authoritative legal source and verification date; missing or unverified rules block the affected PAYE/statutory calculation rather than falling back to invented values.

## Recruitment and onboarding

Internal recruitment records are organization-scoped. Most candidate, application, interview, offer, onboarding, document, and probation operations require `recruitment.manage`; requisition submission also permits `recruitment.requisition.create`, and approval actions require `recruitment.approve` or `recruitment.approve.all`. Salary ranges and offer compensation require `recruitment.salary.read` or `recruitment.salary.manage`. Department managers' views and approval actions are restricted to their authorized department. Public endpoints expose only published vacancy data or use an unguessable offer-response token.

| Method | Path | Access | Purpose |
|---|---|---|---|
| `GET` | `/careers/{organization_slug}/` | Public, throttled | List/filter currently published vacancies for an organization; only vacancies past their deadline are excluded. |
| `POST` | `/careers/{organization_slug}/vacancies/{vacancy_uuid}/apply/` | Public, throttled (5/hour) | Submit candidate details and CV/cover letter. Includes a honeypot and file validation. Duplicate applications return a generic `202` response without creating another application. |
| `GET` | `/recruitment/dashboard/` | `recruitment.read` or `.manage` | Database-derived pipeline, vacancy, interview, offer, onboarding, and probation metrics, scoped to the caller's department unless they have organization-wide manage permission. |
| `GET` | `/recruitment/reports/` | `recruitment.manage` | CSV application/pipeline report; supports `department`, `vacancy`, and `status` filters. |
| `GET`, `POST`, `PATCH` | `/recruitment/requisitions/`, `/recruitment/requisitions/{uuid}/` | `recruitment.manage` or requisition-create permission for creation/submission | Create/update requisitions. `POST .../{uuid}/submit/`, `/approve/`, and `/reject/` run the configured sequential workflow and retain approval history. |
| `GET`, `POST`, `PATCH` | `/recruitment/vacancies/`, `/recruitment/vacancies/{uuid}/` | `recruitment.manage` | Manage vacancies. `POST .../{uuid}/publish/`, `/close/`, and `/archive/` control public availability and lifecycle. |
| `GET`, `POST`, `PATCH` | `/recruitment/candidates/`, `/recruitment/applications/`, `/recruitment/screenings/` | `recruitment.manage` | Manage candidate profiles, applications, status transitions, screening notes, and decisions. Candidate document downloads use the authenticated application document action; candidate anonymization is available only after active applications are resolved and the candidate is not linked to an employee. |
| `GET`, `POST`, `PATCH` | `/recruitment/interviews/`, `/recruitment/interview-assessments/`, `/recruitment/criteria/` | `recruitment.manage` | Schedule interview stages and panel members, record individual assessments, and configure evaluation criteria. |
| `GET`, `POST`, `PATCH` | `/recruitment/offers/`, `/recruitment/offers/{uuid}/` | Read: `recruitment.manage`; compensation writes: `recruitment.salary.manage` | Create and manage offers. Actions `/submit/`, `/approve/`, `/reject/`, `/issue/`, and `/convert/` implement approval, issuance, and conversion. Conversion requires candidate acceptance and completion of required onboarding tasks, and is transactional. |
| `GET`, `POST` | `/recruitment/public-offers/{token}/` | Public capability token, throttled (10/hour) | Candidate offer view and response. The token grants access only to its associated offer. |
| `GET`, `POST`, `PATCH` | `/recruitment/onboarding/templates/`, `/recruitment/onboarding/template-tasks/`, `/recruitment/onboarding/`, `/recruitment/onboarding/tasks/` | `recruitment.manage` | Configure reusable onboarding task templates, assign tasks, and record task completion. Required document tasks require a matching document before completion. |
| `GET`, `POST` | `/recruitment/onboarding/documents/` | `recruitment.manage` | Upload/download onboarding documents through private authenticated storage; responses do not expose public file URLs. |
| `GET`, `POST`, `PATCH` | `/recruitment/probation/` | `recruitment.manage` | Create and update probation reviews and decisions. |
| `GET`, `POST` | `/recruitment/workflow-steps/`, `/recruitment/notifications/` | Workflow: `recruitment.manage`; notifications: `recruitment.read` and caller-only | Configure requisition/offer approval sequences and read/mark the caller's in-app notifications. |

Public applications and candidate notification delivery are API/in-app only; email delivery, external calendar synchronization, and automated candidate ranking are not implemented. Use private file storage and a shared cache backend in production.

## Performance management

Performance records are organization-scoped and use the authenticated membership's employee scope. `performance.read` gives access to self and authorized reporting records; `performance.read.all` or `performance.manage` permits organization-wide reads. Writes and review actions are separately guarded. Department managers are limited to their reporting scope. The seeded `Super Administrator` role is not automatically granted confidential performance permissions; explicitly assign permissions according to organizational policy. Anonymous feedback identities additionally require `performance.feedback.identity`.

| Method | Path | Permission / scope | Purpose |
|---|---|---|---|
| `GET`, `POST`, `PATCH` | `/performance/cycles/`, `/performance/cycles/{uuid}/` | `performance.read`; `performance.manage` for writes | Configure review cycles, dates, rating weights, deadlines, and eligible groups. Actions `/schedule/`, `/activate/`, `/close/`, `/complete/`, and `/archive/` control lifecycle. Activation provisions an idempotent assessment per eligible employee and locks approval stages. |
| `GET`, `POST`, `PATCH` | `/performance/approval-stages/`, `/performance/approval-stages/{uuid}/` | `performance.manage` | Configure ordered per-cycle self, manager, department head, HR, and final stages before activation. HR/final stages require one named reviewer or reviewer role. |
| `POST` | `/performance/assessments/{uuid}/stage-decision/` | Current stage reviewer | Approve, reject, or return the current stage with a required comment and optional rating. Stage skipping and duplicate decisions are rejected; return records a revision and resumes the returning stage after employee resubmission. |
| `GET` | `/performance/approval-history/` | Assessment employee scope | Read actor, stage, decision, comment, rating, and timestamp history. |
| `GET`, `POST`, `PATCH` | `/performance/objectives/`, `/performance/kpis/` | Self/direct-report scope; manage for organization objectives | Create and cascade organization, department, and employee objectives; update progress and KPI actuals. KPI scoring supports configured higher/lower-is-better, target-range, percentage-completion, or manual methods. |
| `GET`, `POST`, `PATCH` | `/performance/assessments/` | Employee self, direct manager, or authorized reviewer | Create and update assessment records. `/create-self/` idempotently creates a self-assessment for an active cycle; `/submit-self/`, `/manager-review/`, and `/request-revision/` enforce the review lifecycle and retain revision snapshots. |
| `GET` | `/performance/assessment-revisions/` | Assessment employee, manager, or authorized reviewer | Read retained assessment revision history in the caller's permitted scope. |
| `GET`, `POST`, `PATCH` | `/performance/rating-scales/`, `/performance/competencies/`, `/performance/competency-mappings/` | `performance.manage` for configuration | Configure rating scales, competencies, and mappings to positions, departments, or job grades. |
| `GET`, `POST`, `PATCH` | `/performance/competency-assessments/` | Employee self, direct manager, or authorized reviewer | Record competency ratings against the employee's assessment; mapping and cycle state are validated. |
| `GET`, `POST` | `/performance/feedback/` | Authenticated eligible peer, direct report, or reviewer | Submit scoped feedback and retrieve visible feedback. `/360-summary/` enforces the cycle's minimum anonymous response threshold; reviewer identity and anonymous response metadata remain protected. |
| `GET`, `POST` | `/performance/evidence/`, `/performance/evidence/{uuid}/download/` | Employee self, direct manager, or `performance.manage` | Upload signature-validated PDF/JPEG/PNG/WebP evidence with organization size policy to private storage; download is authenticated, scoped, audited, and blocked when required scanning is incomplete. No public URL is returned. |
| `GET`, `POST`, `PATCH` | `/performance/evidence-policy/` | `performance.manage` | Configure maximum file size, allowed formats, required scanning, and evidence retention days/action. |
| `GET`, `POST`, `PATCH` | `/performance/pips/`, `/performance/pip-history/` | Employee self, direct manager, HR, or authorized PIP approver | Create and manage performance improvement plans. `/submit/`, `/approve/`, and `/update-status/` actions support documented status decisions and extensions; history retains actors and decision details. |
| `GET`, `POST`, `PATCH` | `/performance/development-recommendations/` | Employee self, direct manager, or HR | Record skill and competency gaps, training subjects, priority, and suggested date. `/training-feed/` returns approved recommendations as integration data and explicitly reports `enrollment_created: false`; no course or enrollment is created. |
| `GET`, `POST`, `PATCH` | `/performance/reminder-policy/` | `performance.manage` | Configure self, manager, HR, and PIP reminder offsets plus overdue escalation policy. |
| `GET`, `PATCH` | `/performance/notifications/`, `/performance/notifications/{uuid}/read/` | Caller only | View and mark the caller's in-app performance notifications read. |
| `GET` | `/performance/dashboard/?cycle=&department=&branch=&position=&employee=&manager=&status=` | `performance.read` and employee scope | Return scoped performance and KPI trends, department comparisons, objective/review completion, competency gaps, PIP outcome counts, exact rating distribution, and workflow totals. Confidential feedback/comments are excluded; formulas and empty-data behavior are documented in [performance management](performance-management.md#analytics-and-calculation-methods). |
| `GET` | `/performance/reports/?cycle=&department=&branch=&position=&employee=&manager=&status=` | `performance.read` and employee scope | Download a scoped CSV report. Anonymous feedback identities are excluded from standard exports. |

Ratings and KPI calculations use decimal arithmetic. The default overall rating is a configured weighted self/manager score; cycles must use weights totalling 100%. Schedule `python backend/manage.py process_performance_jobs` daily for in-app reminders, escalations, incomplete-cycle notices, and evidence retention. Email delivery and training enrollment remain future integrations. See [performance workflow and configuration](performance-management.md).

## Training & Development

| Method | Path | Permission / scope | Purpose |
|---|---|---|---|
| `GET`, `POST`, `PATCH` | `/training/courses/`, `/training/courses/{uuid}/` | `training.read`; `training.manage` for writes | Create/manage courses; non-administrators see published courses only. Courses move draft → published → archived. Only published courses accept enrollments. `POST /{uuid}/archive/` archives a course. |
| `GET`, `POST` | `/training/enrollments/` | Employee or direct manager; `training.manage` for authorized employees | Request enrollment in a published course, usually with course, optional due date, notes, and optional approved `recommended_source`. Uniqueness and capacity are checked server-side. |
| `POST` | `/training/enrollments/create-self/` | `training.read` plus linked employee profile | Request a course for the signed-in employee without trusting a client-supplied employee ID. |
| `POST` | `/training/enrollments/{uuid}/approve/`, `/reject/` | `training.manage` | Decide a requested enrollment with a required comment. Actor, timestamp, decision, and comment are preserved in approval history. |
| `POST` | `/training/enrollments/{uuid}/progress-update/` | Enrolled employee or `training.manage` | Update integer progress from 0 to 100. At 100%, enrollment is completed and timestamped. |
| `POST` | `/training/enrollments/{uuid}/cancel/` | Enrolled employee or `training.manage` | Cancel a requested or approved enrollment. |
| `POST` | `/training/enrollments/{uuid}/mark-failed/` | `training.manage` | Mark an active enrollment failed with a required reason. |
| `GET` | `/training/enrollments/integration-feed/` | Training read and employee scope | Return enrollment data linked to approved Phase 9 recommendations; explicitly reports `lms_enrollment_created: false`. |
| `GET` | `/training/approval-history/` | Training read and employee scope | Read immutable enrollment approval decisions and comments. |
| `GET`, `POST` | `/training/certificates/` | Employee/direct-report scope; `training.manage` for issue | Retrieve scoped certificates or issue one for a completed 100% enrollment. Certificate number is organization-unique and enrollment-unique. |
| `GET`, `POST`, `PATCH` | `/training/reminder-policy/` | Read permission; `training.manage` for changes | Configure upcoming reminder offsets, overdue escalation delay, and enablement. |
| `GET`, `POST` | `/training/notifications/`, `/training/notifications/{uuid}/read/` | Caller only | Read or mark the caller's idempotent in-app training notifications. |
| `GET` | `/training/dashboard/?department=&employee=&manager=` | `training.read` and employee scope | Return scoped counts, course/department groupings, completion trends, overdue enrollments, and recommendation conversion counts. Empty completion denominator returns `null`. |

Approved performance development recommendations can be linked to the same employee with `recommended_source`; no duplicate recommendation or automatic enrollment is created. See [training and development](training-development.md) for lifecycle rules, formulas, and scheduler configuration.

## Employee Self-Service (ESS)

ESS endpoints require `ess.access` or `ess.manage`, active membership, and a linked employee profile for personal data. The backend scopes personal records to the authenticated employee. Suspended/terminated/inactive employee profiles cannot access ESS. HR actions require `ess.manage` (or existing employee management permission); payroll self-service is separately restricted to the caller's own approved or locked payroll runs.

| Method | Path | Permission / scope | Purpose |
|---|---|---|---|
| `GET` | `/ess/dashboard/`, `/ess/profile/` | `ess.access`, linked employee | Read actual self-scoped profile and module summaries. |
| `GET` | `/ess/attendance/` | `ess.access`, linked employee | Read own attendance, shifts, and holidays; use existing attendance clock and correction APIs for actions. |
| `GET`, `POST`, `PATCH` | `/ess/profile-change-requests/`, `/{uuid}/submit/`, `/{uuid}/review/` | Owner for draft/submit; HR for review | Request updates to supported personal fields; HR approval applies supported changes and retains previous values and event history. |
| `GET`, `POST` | `/ess/document-requests/`, `/{uuid}/review/` | Owner; HR review | Request HR letters; issuance links a previously stored private employee document. No legal letter is generated automatically. |
| `GET`, `POST` | `/ess/general-requests/`, `/{uuid}/review/` | Owner; HR review | Submit and track general HR inquiries. |
| `GET` | `/ess/requests/` | `ess.access`, linked employee | Aggregate own profile, document, general, attendance correction, and leave requests with ESS decision history. |
| `GET` | `/ess/payroll/` | `ess.access`, linked employee | Read own approved/locked payroll periods and breakdown; excludes bank data. |
| `GET` | `/ess/performance/`, `/ess/training/` | `ess.access`, linked employee | Read own module records; writes remain in their existing feature APIs. |
| `GET`, `POST`, `PATCH` | `/ess/announcements/`, `/{uuid}/publish/`, `/{uuid}/acknowledge/` | Employee audience scope; HR for manage/publish | Publish and read department/branch/status-targeted notices with optional acknowledgements. |
| `GET`, `PATCH` | `/ess/notifications/` | `ess.access`, recipient only | Aggregate own existing in-app module notices and mark them read. |

`permissions.0011_ess_permissions` seeds ESS access for employees and department managers and ESS management for HR Administrator and HR Officer roles. No Phase 11 scheduler was needed. See [employee self-service](employee-self-service.md) for lifecycle, supported fields, and limitations.

## Departments and audit

- `GET /departments/`, `GET /positions/` require `department.read`; create/update methods require `department.manage`.
- `GET /audit-logs/` requires `audit.read`. Audit metadata contains field names and state transitions, not copied employee values.

## Seeded roles

The permission migration creates `Super Administrator`, `HR Administrator`, `HR Officer`, `Finance Officer`, `Department Manager`, and `Employee`. Super/HR administrators can view and update compensation; HR officers can manage employee records and sensitive personal details but not compensation or deactivation; finance users receive basic employee directory fields only; managers are scoped to direct reports; employee users are scoped to their own profile. All roles with dashboard access can see organization-level aggregates, while recent hire names are limited to HR and direct-report permissions.

Performance access is permission-specific: `HR Administrator` and `HR Officer` receive the seeded management/review permissions, `Department Manager` and `Employee` receive scoped read access, and `Authorized Approver` receives organization-wide review and PIP approval access. The `Super Administrator` role is not automatically granted any performance permission. Anonymous feedback identity access is limited to the HR Administrator grant by default.

## Error behavior

DRF validation errors return `400`; missing/invalid authentication returns `401`; missing permissions return `403`; records outside the caller's scope return `404`. The API does not expose password hashes, refresh tokens, file storage keys, or cross-tenant existence details.
