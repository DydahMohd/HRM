# Performance management

Phase 9 provides organization-scoped review cycles, executable approval stages, reminders, objectives, KPI and competency analytics, feedback, improvement plans, development recommendations, private evidence, and audited reports. It reuses the existing Organization, Employee, Department, Position, JobGrade, permissions, notification, and audit models/services.

## Review cycles and approval workflow

HR configures ordered stages on each draft or scheduled cycle through `/api/v1/performance/approval-stages/`. Supported stage types are employee self-assessment, line manager, department head, HR review, and final approval. HR/final stages require exactly one named reviewer or organization role. Self, manager, and department-head stages resolve their reviewer from the employee reporting structure. Stages can be enabled or disabled before activation; activation locks the cycle's stage configuration.

Activation provisions one assessment per eligible employee and starts at the first enabled stage. The employee submits through `submit-self`; each reviewer then acts on the current stage through `stage-decision`. A stage cannot be selected or skipped by the caller. Decisions require comments and are transactionally recorded with actor and timestamp. Approve advances one stage, reject ends the workflow, and return captures the prior assessment in revision history and sends it back to the employee before resuming the returning stage. Repeated decisions fail because the assessment is no longer awaiting that stage. `/approval-history/` exposes the retained decision history in the caller's employee scope.

Cycles without configured approval stages keep the legacy self-assessment and direct-manager review flow. Overall rating is the weighted self and manager score using the cycle weights, which must total 100%.

## Reminders and scheduled processing

Each organization has a reminder policy with day offsets for self-assessment deadlines, manager reviews, HR approvals, and PIP reviews, plus an overdue escalation delay and HR escalation option. The command is safe to rerun: notification uniqueness is enforced by organization, recipient, category, and source object. In-app delivery status and timestamp are stored; email is not sent.

Schedule this command daily using the deployment scheduler (for example, Windows Task Scheduler or cron):

```powershell
.\.venv\Scripts\python.exe backend\manage.py process_performance_jobs
```

Use `--as-of YYYY-MM-DD` for controlled runs or `--organization <uuid>` for one organization. The job creates upcoming and overdue reminders, escalates overdue assessments/PIP reviews to the employee's manager and configured HR roles, notifies HR about incomplete cycles, and processes evidence retention. Configure a non-overlapping daily schedule, production database credentials, private upload storage, centralized logs, and failure alerts.

## Development recommendations and training boundary

Development recommendations record category, employee, required skills, competency gaps, recommended training subjects, priority, suggested completion date, and review state. HR can review or defer them. The read-only `training-feed` API returns approved recommendations with `enrollment_created: false`; it is the integration boundary for a future Training & Development module. Phase 9 creates no courses, enrollments, or training records.

## Analytics and calculation methods

The dashboard and CSV report query current tenant records and apply the same organization and employee scope as the rest of the performance API. Department, branch, position, employee, manager, cycle, and status filters narrow the caller's existing scope. Empty denominators produce `null` rates; missing ratings and KPI actuals are excluded from averages. Confidential feedback messages and competency comments are not included in analytics.

- **Performance trend:** completed assessments grouped by review cycle; reports count and mean overall rating. Cycles are ordered by start date.
- **KPI achievement trend:** mean stored achievement percentage and measured KPI count grouped by cycle. KPI achievement follows its configured calculation method and missing achievements are excluded.
- **Department comparison:** completed assessment count and mean overall rating by employee department.
- **Objective completion:** completed objectives divided by all in-scope objectives, as a percentage. Cancelled objectives remain in the denominator because they are part of the recorded objective set.
- **Review completion:** completed assessments divided by all in-scope assessments.
- **Competency gaps:** per competency, compute the mean rating and mean applicable expected rating; gap is `max(expected − observed, 0)`. Expected values come from the most specific matching position/department/job-grade mapping. If no mapped expectation applies, gap is `null`.
- **PIP outcomes:** count plans by stored status, including completed and unsuccessful outcomes.
- **Rating distribution:** completed assessment count for each exact overall rating value.

All aggregates are computed from database rows and tenant/scoped querysets. Performance notes, feedback, and competency comments are never returned by dashboard aggregates. CSV export requires performance read permission and is scoped and audited.

## Evidence security, scanning, and retention

Evidence accepts only supported PDF/JPEG/PNG/WebP file signatures, validates image content, enforces an organization-configured size limit (up to 10 MB), normalizes the display filename, and stores content under a generated private storage key. `PRIVATE_UPLOAD_ROOT` must remain outside public/static web roots; production may replace it with private object storage. The API never returns a public file URL. Downloads go through an authenticated, tenant/scope-checked endpoint, emit private/no-store headers, and create an audit event.

An optional scanner callable is configured with `PERFORMANCE_MALWARE_SCANNER` as a Python import path. It receives the uploaded file and must return `True` for verified or `False` for rejected. Without it, evidence is marked `unscanned` or `pending_scan` depending on policy. When `require_scanning` is enabled, pending, unscanned, and rejected evidence cannot be downloaded. No malware scan is claimed unless a scanner is configured and returns a passing verdict. Production must configure, monitor, and test its scanner before enabling required scanning.

The evidence policy can set `retention_days` and choose `archive` or `delete`. The daily job archives evidence or removes file bytes while retaining metadata and audit history. Configure retention only after the organization's records schedule, legal holds, backups, and deletion requirements are approved. Manual archival is permission-gated and audited.

## Security and authorization

- Organization and employee-scope restrictions are enforced in backend querysets and actions, independently of frontend navigation.
- Approval decisions are limited to the current stage's assigned manager, department head, named reviewer, or active organization role member.
- Anonymous feedback identities remain protected by the existing threshold and `performance.feedback.identity` permission.
- CSV reports omit feedback and comments, and require read permission with employee scoping.
- Evidence downloads require employee scope or performance management permission; required malware scanning is checked again at download time.
- Notifications are visible only to their recipient. Approval history and revision records follow employee scope.

## Database changes

Migration `0008_performanceapprovalevent_performanceevidencepolicy_and_more.py` adds workflow stages/events, evidence/reminder policies, assessment workflow references, scan and delivery state, development recommendation fields, and scoped indexes. It is needed because workflow state, history, scan/retention state, and notification delivery state cannot be represented safely by the previous schema. Migration `0009_performance_permissions.py` seeds Phase 9 permission grants. No duplicate employee, organization, notification, or training models were added.

Apply migrations with `python backend/manage.py migrate`. Before deployment, set `DJANGO_SECRET_KEY`, `EMPLOYEE_DATA_ENCRYPTION_KEY`, `PRIVATE_UPLOAD_ROOT`, database credentials, and (if required) `PERFORMANCE_MALWARE_SCANNER`; configure the job scheduler and private backups.
