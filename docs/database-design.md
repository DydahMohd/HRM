# SmartHR Database Design Proposal

This document describes implemented tables as well as future proposals. Organization profile, workforce structure, attendance, leave, payroll, recruitment, and onboarding are implemented and migrated; remaining proposed entities are identified below.

Phase 12 also adds organization-owned `saved_reports`, `report_schedules`, and `report_schedule_runs`. They store creator-owned configurations and in-app schedule results; analytics otherwise query existing module models without duplicating records.

## Modeling principles

- Use UUID primary keys for externally referenced entities.
- Put `organization_id` on every tenant-owned record, with a non-null foreign key and indexes beginning with that tenant key where queries are tenant-scoped.
- Derive the active organization from the authenticated membership. Validate same-organization relationships in application services and database constraints where feasible.
- Store timestamps in UTC and retain the relevant IANA time zone on organization/work schedule configuration.
- Keep employment changes as effective-dated records instead of overwriting history. Use explicit status enums and database constraints for invariants.
- Use separate tables for sensitive domains and enforce authorization before querying/serializing them.

Employee status includes `active`, `on_leave`, `inactive`, `suspended`, `terminated`, `resigned`, and `retired`; status changes are effective-dated and retained in `employee_history`. The dedicated leave domain maintains date-ranged requests and approval history, and attendance derives on-leave status from approved leave dates. Employee photos and documents are stored outside public media paths; downloads require employee-scoped API authorization. National identification numbers are encrypted with a separately managed Fernet key.

## Core entities and relationships

```text
Organization 1---* Membership *---1 User
Organization 1---* Department
Organization 1---* Position
Organization 1---* Branch
Organization 1---* JobGrade
Organization 1---* WorkLocation
Organization 1---* Employee 1---* EmployeeHistory
Employee 1---* EmploymentContract 1---* ContractExpiryNotification
Employee 1---* EmployeeDocument
Employee 1---* EmployeeShiftAssignment *---1 Shift
Employee 1---* AttendanceRecord 1---* AttendanceBreak
Employee 1---* AttendanceCorrectionRequest 1---* AttendanceRevision
Employee 1---* LeaveRequest 1---* LeaveApproval 1---* LeaveApprovalEvent
Employee 1---* LeaveBalanceEntry
Organization 1---* LeaveType
Organization 1---* LeavePolicy
Organization 1---* LeaveWorkflowStep
LeaveApproval 1---* LeaveApprovalDelegation
User 1---* LeaveNotification
Organization 1---* AttendancePolicy
Organization 1---* Holiday *---* Branch
Employee *---0..1 User
Department 1---* Employee (current assignment; transfers recorded in EmployeeHistory)
Position 1---* Employee (current assignment; changes recorded in EmployeeHistory)
Department 1---* Department (parent/child reporting hierarchy)
Department 0..1---1 Employee (department manager)
Position 0..1---1 Position (position reporting hierarchy)
Branch 1---* Employee (current assignment; transfers recorded in EmployeeHistory)
WorkLocation 1---* Employee (current assignment; changes recorded in EmployeeHistory)

Employee 1---* PayrollEntry *---1 PayrollRun
Employee 1---* AssetAssignment *---1 Asset
Employee *---* TrainingCourse through TrainingEnrollment

Organization 1---* PerformanceCycle
PerformanceCycle 1---* Objective 1---* KPI
Employee 1---* Assessment 1---* AssessmentRevision
Assessment 1---* CompetencyAssessment *---1 Competency
Competency *---* Position / Department / JobGrade through CompetencyMapping
Employee 1---* Feedback (reviewer and recipient are employees)
Employee 1---* PerformanceEvidence
Employee 1---* PerformanceImprovementPlan 1---* PIPHistory
Employee 1---* DevelopmentRecommendation
User 1---* PerformanceNotification

Organization 1---* AuditEvent
Organization 1---* Notification
```

## Proposed tables

| Domain | Tables | Important fields / constraints |
|---|---|---|
| Tenant and access | `organizations`, `users`, `memberships`, `roles`, `permissions`, `role_permissions`, `membership_roles` | Membership unique on `(organization_id, user_id)`; roles scoped or explicitly global; record membership status and MFA state without mixing tenant profile data into global identity. |
| Structure (implemented) | `departments`, `positions`, `job_grades`, `branches`, `work_locations` | Tenant-scoped codes; department parent/manager links; positions link departments, grades, and reporting positions; work locations support office/branch/remote/hybrid; branch managers and employee assignment links are tenant-validated. Department, employee-manager, and position reporting cycles are rejected. |
| Organization profile (implemented) | `organizations`, `organization_settings` | Organization name/status, logo URL, registration/TIN, email/phone/address, website/country/currency; IANA time zone remains in the existing per-organization settings record. TIN and registration data are administrator-only in the API. |
| Employee (implemented) | `employees`, `employee_contacts`, `employee_addresses`, `employee_emergency_contacts`, `employee_documents`, `employment_contracts`, `employee_history`, `contract_expiry_notifications` | Tenant-scoped employee number uniqueness; encrypted national ID; private photo/document files; department, position, reporting manager, branch, and work-location assignments; organizational changes are retained in dated history with actor/reason; compensation and status history remain permission-gated. |
| Recruitment (implemented) | `recruitment_workflow_steps`, `job_requisitions`, `vacancies`, `candidates`, `applications`, `application_events`, `candidate_screenings`, `recruitment_criteria`, `interviews`, `interview_panel_members`, `interview_assessments`, `recruitment_approvals`, `job_offers`, `recruitment_notifications` | Tenant-scoped requisitions and sequential approvals; candidates deduplicated by case-insensitive email within an organization; application history retained; interview assessments attributed to panel members; offer compensation permission-gated; candidate anonymization is blocked while applications are active or an employee link exists. |
| Onboarding and probation (implemented) | `onboarding_templates`, `onboarding_template_tasks`, `onboardings`, `onboarding_tasks`, `onboarding_documents`, `probation_reviews` | Reusable workflows, required task/document completion, private document storage, and probation review; candidate-to-employee conversion reuses existing employee/employment models in a transaction. |
| Attendance (implemented) | `attendance_records`, `attendance_breaks`, `attendance_policies`, `shifts`, `employee_shift_assignments`, `holidays`, `attendance_correction_requests`, `attendance_revisions` | Unique employee attendance date per organization; UTC-aware clock/break times with organization-local dates; effective-dated non-overlapping shift assignments; organization and optional branch holiday applicability; reviewed corrections retain before/after snapshots and actor/reason. Missing/holiday/weekend/leave statuses are derived and do not create fake attendance rows. |
| Leave (implemented) | `leave_types`, `leave_policies`, `leave_workflow_steps`, `leave_requests`, `leave_approvals`, `leave_approval_events`, `leave_approval_delegations`, `leave_balance_entries`, `leave_notifications` | Tenant-scoped types, entitlement/accrual policy, request dates and approvals; every decision and delegation retains actor/reason; balances are derived from uniquely keyed ledger entries; supporting documents use private storage. Approved leave is reflected in attendance without creating synthetic attendance records. |
| Payroll (implemented) | `salary_structures`, `employee_salaries`, `salary_revisions`, `allowance_types`, `employee_allowances`, `deduction_types`, `employee_deductions`, `statutory_rules`, `payroll_periods`, `payroll_runs`, `payroll_components`, `payslips`, `employee_loans`, `loan_repayments`, `payroll_approvals`, `payroll_payments`, `payroll_audit_logs` | Effective-dated tenant-owned salary and statutory configuration; immutable salary revisions and append-only loan/approval history; unique employee-period payroll runs; decimal gross/net/component amounts; private payslips; prepared bank schedules and reconciliation records. |
| Performance management (implemented) | `performance_cycles`, `performance_workflow_stages`, `performance_approval_events`, `objectives`, `kpis`, `rating_scales`, `assessments`, `assessment_revisions`, `competencies`, `competency_mappings`, `competency_assessments`, `feedback`, `performance_evidence`, `performance_evidence_policies`, `performance_improvement_plans`, `pip_history`, `development_recommendations`, `performance_reminder_policies`, `performance_notifications` | Tenant-scoped cycles and sequential stage execution with actor-attributed history; cascaded objectives, configurable KPI methods and weighted ratings; unique employee-cycle assessments with retained revisions; mapped competency gaps; threshold-protected anonymous feedback; private evidence with scan/retention state; auditable PIP decisions and idempotent notifications. Visibility is permission and employee-scope limited. |
| Payroll | `payroll_runs`, `payroll_entries`, `payroll_components` | Strict role/object access; currency and period explicit; immutable finalized runs with controlled correction/void process; never expose payroll fields through general employee serializers. |
| Training & Development (Phase 10 implemented) | `training_courses`, `training_enrollments`, `training_approval_events`, `training_certificates`, `training_notifications`, `training_reminder_policies` | Organization-scoped course catalogue, idempotent employee/course enrollment, decision history, database-constrained progress and completion, eligible certificate issuance, scoped analytics, and deduplicated in-app reminders. Approved performance recommendations are linked by FK without duplication. External LMS/content integrations remain future work. |
| Employee Self-Service (Phase 11 implemented) | `ess_profilechangerequest`, `ess_hrdocumentrequest`, `ess_generalhrrequest`, `ess_essrequestevent`, `ess_hrannouncement`, `ess_announcementacknowledgement` | New request and announcement state only. Every request references the existing employee record; issued documents link to existing private employee documents. Audience links target existing departments/branches. Attendance, leave, payroll, performance, training, and notification facts remain in their existing tables. |
| Documents and assets | `employee_documents`, `assets`, `asset_assignments` | Employee files use private filesystem storage by default and authenticated API downloads; production should use private object storage, malware scanning, encrypted backups, and retention controls. Track asset assignment/return condition. |
| Operations | `audit_events`, `notifications`, `organization_settings` | Append-only audit records; indexed by tenant/time/actor/object; notification delivery state kept separate from sensitive payloads. |

## Integrity and indexing

- Add composite indexes such as `(organization_id, status)`, `(organization_id, department_id)`, `(organization_id, employee_id, effective_from)`, and `(organization_id, created_at)` based on endpoint query patterns.
- Use unique constraints with `organization_id` for natural identifiers and codes.
- Use foreign keys with intentional deletion behavior; avoid cascading deletes for payroll, audit, or legally retained records.
- Validate date ranges and mutually exclusive states at the service layer and with database constraints when expressible.
- Treat finalized payroll, audit events, and approval history as append-only; corrections create explicit compensating records.
- Attendance corrections retain a separate revision snapshot and audit event; do not directly overwrite attendance outside the approved correction workflow.
- Use `EXPLAIN ANALYZE` against representative tenant data before adding dashboard aggregation queries to production.

## Open decisions and production considerations

- Candidate data retention periods and applicable privacy/legal deletion requirements.
- Configure private object storage, malware scanning, encrypted backups, and retention controls for recruitment documents.
- Configure a shared cache for distributed public-endpoint throttling; local-memory cache is not suitable for multi-process production.
- Whether a person can belong to multiple organizations and how cross-tenant identity is represented.
- Employee-number generation and historical rehire policy.
- Data residency, retention, legal hold, and right-to-erasure requirements.
- Payroll currency precision, rounding, approval, finalization, and correction rules.
- File storage provider, encryption/key ownership, malware scanning, and retention.
- Whether PostgreSQL row-level security is adopted in addition to mandatory application-level tenant scoping.
