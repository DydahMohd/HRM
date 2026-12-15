# Employee Self-Service (Phase 11)

ESS is a tenant-scoped employee workspace layered over existing HR records. It does not duplicate employee, attendance, leave, payroll, performance, training, or module notification records. Employees must have an active organization membership, active user account, linked employee profile, `ess.access` permission, and an eligible employment status. Suspended, inactive, terminated, resigned, and retired employee profiles cannot use ESS. HR users with `ess.manage` can review ESS submissions and manage announcements.

## Workspace

`/ess` provides a personalized dashboard based on persisted data: employee profile, today's attendance and recorded history count, leave balance ledger, pending leave, latest approved/locked payroll run, completed performance review, objectives, enrollments, open ESS requests, work anniversary summary, and recent module notifications. No sample values are synthesized. The payroll portion only returns approved/locked runs; salary and payslip APIs do not reveal draft or calculated payroll to employees.

The profile view reads the existing employee, contact, address, emergency contact, contract, and private document records. Employee documents link to the existing authenticated employee document download route. Profile changes are staged separately and do not write to the employee until HR approves them. Supported approval-applied fields are legal/preferred names, date of birth, nationality, gender, and marital status. HR actions require comments and preserve old scalar values, requested values, actor/time decisions, and audit events. Other sensitive fields remain HR managed.

## Existing module workflows

ESS reuses attendance clock/break and correction endpoints, leave requests and the ledger-calculated leave balance, payroll runs/payslip generation, performance objectives/assessments/evidence, and training courses/enrollments/certificates. `GET /api/v1/ess/attendance/`, `/performance/`, and `/training/` return current-employee-only summaries. Detailed changes and approvals continue through each module's existing workflow and validation. The ESS API never accepts an employee UUID for these personal records.

Payslip access is restricted to the authenticated employee's approved or locked run. HR payroll read permissions retain their existing administrative scope. Bank details and another employee's pay are excluded. PDF download uses the existing authenticated private response; the browser receives no public file URL.

## Requests and announcements

- Profile changes: create a draft at `POST /api/v1/ess/profile-change-requests/`, submit with `POST /{id}/submit/`, and review through the HR-only `POST /{id}/review/` action. Decisions are `under_review`, `approved`, or `rejected`.
- HR letters: `POST /api/v1/ess/document-requests/` and HR `POST /{id}/review/`. HR must approve before issuing. Issuing links a previously uploaded, private employee document; the API does not generate legally binding letters.
- General inquiries: `POST /api/v1/ess/general-requests/`; HR can update review status through `POST /{id}/review/`.
- `GET /api/v1/ess/requests/` aggregates the caller's ESS, attendance correction, and leave requests with decision history. Underlying leave and attendance workflows remain authoritative.
- HR announcements use `/api/v1/ess/announcements/`. HR creates drafts and publishes them explicitly. Published announcements may target departments, branches, and employee statuses, with optional one-per-employee acknowledgement. All audience links must belong to the current organization.
- `GET` and `PATCH /api/v1/ess/notifications/` aggregate the caller's existing leave, performance, recruitment, and training notices and mark one of those notices read. Delivery is in-app only.

## API endpoints

All endpoints require an authenticated active organization membership and ESS permission.

| Endpoint | Purpose |
|---|---|
| `GET /api/v1/ess/dashboard/` | Current employee dashboard and recent notices |
| `GET /api/v1/ess/profile/` | Personal profile, contracts, and authorized document download links |
| `/api/v1/ess/profile-change-requests/` | Employee-owned changes and HR review/history |
| `GET /api/v1/ess/attendance/` | Own attendance history, shifts, and holidays |
| Existing `/api/v1/attendance/today/`, `/clock-in/`, `/clock-out/`, `/break-start/`, `/break-end/`, and `/attendance/corrections/` | Clock actions and correction submission/review |
| Existing `/api/v1/leave/requests/`, `/balances/`, and `/notifications/` | Leave applications, ledger balances, and notifications |
| `GET /api/v1/ess/payroll/` and existing `/api/v1/payroll/runs/{id}/payslip/` | Own finalized payroll and authenticated PDF |
| `GET /api/v1/ess/performance/` | Own objectives, KPIs, released assessments, recommendations, and plans |
| `GET /api/v1/ess/training/` | Own enrollments/certificates and published catalogue |
| `/api/v1/ess/document-requests/`, `/general-requests/`, and `/requests/` | Letter and HR inquiry tracking |
| `/api/v1/ess/announcements/` | Audience-scoped announcements and acknowledgement |
| `GET`, `PATCH /api/v1/ess/notifications/` | Current employee's existing module notices |

ESS permissions seeded by `permissions.0011_ess_permissions`: `ess.access` for employees and department managers; `ess.manage` for HR administrators and HR officers. Endpoint object filtering is enforced in the backend; frontend navigation is only presentation.

## Privacy and known limits

Organization UUIDs and related department/branch audiences are validated server-side. Personal reads filter by the authenticated account's linked employee record and do not use caller-supplied employee IDs. Profile update requests record prior scalar values and apply changes only after an HR approval. Payroll list and PDF are limited to approved/locked runs. Announcement acknowledgements are uniquely constrained. Request decisions and announcement actions are audited. CSRF, JWT session refresh, and logout use the existing account implementation.

The existing schema has no employee education/qualification records, HR letter template/rendering service, payroll publication event, or employee notification preference/login history model. Those parts are not represented as implemented. ESS request attachments are not yet supported. Clocking and detailed leave/performance/training forms continue to use existing module pages rather than cloned ESS forms. Requests use the existing workflow tables where available; the ESS request center is an aggregate, not a duplicate approval engine. Email/SMS notifications are not sent. Configure role grants, private upload storage, migrations, backups, HTTPS, and production scheduler/cache according to the existing deployment docs.
