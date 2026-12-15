# Training & Development (Phase 10)

Training reuses the existing organization, employee, permission, audit, and Phase 9 development recommendation records. It provides a course catalogue, enrollment requests, approvals, progress tracking, certificates, dashboard analytics, and in-app notices. It does not host course content or create external LMS records.

## Course lifecycle

Users with `training.manage` create and edit a course with title, organization-unique code, category, provider, delivery method, duration, optional capacity, and dates. New courses default to `draft`. HR/training administrators publish a draft to make it available in the employee catalogue. A published course can be archived; archived courses cannot return to draft or published. Employees with training read access see published courses only. Only published courses accept enrollment requests. Course status, publication, and archival are audited.

## Enrollment lifecycle and approval

An employee can request an enrollment for themself through `POST /api/v1/training/enrollments/create-self/`. A manager can submit `POST /api/v1/training/enrollments/` for a direct report. A training administrator can submit an enrollment for an authorized employee in the same organization. Capacity is checked while locking the course row, and a database unique constraint prevents duplicate `(organization, course, employee)` enrollments, including races.

Requests start in `requested`. A user with `training.manage` approves or rejects a request with a required comment. Each decision creates an immutable actor-attributed approval event with timestamp and comment, and an audit event. A request cannot be decided a second time. Employees can cancel their requested or approved enrollment; managers can only view direct reports and cannot approve or alter their progress without `training.manage`.

After approval, the enrolled employee or a training administrator can update progress to a whole percentage from 0 to 100. Progress is database constrained; 100% and `completed` must agree. A completed enrollment records `completed_at` and cannot be edited back to an active state. Training administrators can mark active enrollments `failed` with a reason. Requested, rejected, approved, in-progress, completed, cancelled, and failed states are supported. Notes are available only on scoped enrollment records; dashboard responses omit them.

## Certificates

Only a completed enrollment with exactly 100% progress is certificate eligible. A training administrator issues a certificate with unique per-organization number, issue date, optional expiry, issuer, and verification URL. One certificate per enrollment is enforced by a one-to-one relationship. Expiry must not precede issue. Certificate list/detail queries apply the employee's own/direct-report scope; `training.manage` can retrieve organization certificates. Certificate issuance is audited and notifies the employee. Automatic PDF generation and public certificate verification are not included.

## Phase 9 recommendation boundary

An enrollment can optionally reference one already approved Phase 9 `DevelopmentRecommendation` for the same employee and organization. The API rejects unapproved, cross-organization, or different-employee links. No recommendation is copied or created automatically. `GET /api/v1/training/enrollments/integration-feed/` returns scoped enrollment and approved recommendation fields, with `lms_enrollment_created: false`. This payload is the integration boundary for a future LMS; enrollment is only created through an authorized training API action.

## Dashboard formulas and filters

The dashboard uses actual database records and accepts `department`, `employee`, and `manager` UUID filters. Filters narrow the caller's existing permission and employee scope; they never widen it. Employees see only themselves. Managers see direct reports. `training.read.all` and `training.manage` may read organization-wide records. Cross-organization objects return no records.

- **Published courses:** count of published courses in the organization.
- **Total enrollments:** count in the caller's filtered employee scope, including rejected/cancelled requests.
- **Requested enrollments:** count with `requested` status.
- **Active enrollments:** count with `approved` or `in_progress` status.
- **Completion count:** count with `completed` status.
- **Completion rate:** completed divided by accepted enrollments (`approved`, `in_progress`, `completed`, `failed`) times 100. Returns `null` when the denominator is zero; rejected and cancelled enrollments are excluded.
- **By course and department:** enrollment and completion counts by course or employee department.
- **Completion trends:** completed enrollments grouped by completion month.
- **Overdue:** active enrollments whose due date is earlier than the current organization-local date.
- **Recommendation conversion:** count of linked enrollments and distinct linked recommendations.

Dashboard data never includes enrollment notes, approval comments, unrelated Phase 9 feedback, or recommendation review comments.

## Notifications and scheduler

In-app notifications cover request receipt, approval, rejection, due-date reminders, overdue notices, course completion, and certificate issue. Each recipient sees only their own notification inbox. Notification deduplication is enforced by organization, recipient, and a stable event key. The reminder policy configures upcoming due-date offsets (default 7, 3, and 1 day) and overdue escalation delay. The scheduled job also notifies training administrators about outstanding requests.

Schedule daily in the deployment scheduler (cron, Windows Task Scheduler, or the hosting platform scheduler):

```powershell
.\.venv\Scripts\python.exe backend\manage.py process_training_jobs
```

Use `--as-of YYYY-MM-DD` for controlled runs or `--organization <uuid>` for a single organization. Repeated runs are safe and do not duplicate notifications. Configure production database access, organization time zones, scheduler logs, and failure alerts. Notifications remain in-app; SMTP delivery is not part of Phase 10.

## Permissions and production configuration

Seeded permissions are `training.read`, `training.read.all`, and `training.manage`. HR Administrators and HR Officers receive manage access; Department Managers and Employees receive scoped read access. The backend checks permissions and object scope for course create/publish/archive, enrollment create, approve/reject/fail actions, progress updates, certificate issue/retrieval, and notification reads. Frontend navigation is permission-aware but does not replace backend authorization.

Apply migrations with `python backend/manage.py migrate`. Configure role grants for any custom training administrator roles, review organization course-capacity and certificate policies, ensure production TLS and database backups, and configure the daily job. No third-party LMS credentials are needed until an integration is separately implemented.

## Migrations and remaining LMS work

`training.0001_initial` creates courses, enrollments, and certificates. `training.0002_trainingapprovalevent_trainingnotification_and_more` adds approval history, notification/reminder policy records, the rejected state, and progress/duration database constraints. `permissions.0010_training_permissions` seeds Phase 10 access grants. These schema changes are required to retain decisions, deliver idempotent notices, configure reminder intervals, and enforce progress rules.

External course content, provider APIs, attendance sync, payment, quizzes/assessments, automatic certificate PDFs, public verification, and email delivery remain future LMS integrations. Phase 10 stops at this integration foundation.
