# SmartHR Database Design Proposal

This document includes implemented tables and future proposals. Organization profile fields/settings, workforce structure, attendance, and the leave domain are implemented and migrated. Other module tables remain proposals until those modules are implemented.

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
Employee 1---* PerformanceReview
Employee *---* TrainingCourse through TrainingEnrollment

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
| Recruitment | `job_requisitions`, `candidates`, `applications`, `interviews` | Requisitions reference position/department; candidate PII access restricted; application state changes audited; retention/deletion policy required. |
| Onboarding | `onboarding_templates`, `onboarding_tasks`, `employee_onboarding_tasks` | Tasks assigned to an employee or responsible user; due date/status; completion actor and timestamp. |
| Attendance (implemented) | `attendance_records`, `attendance_breaks`, `attendance_policies`, `shifts`, `employee_shift_assignments`, `holidays`, `attendance_correction_requests`, `attendance_revisions` | Unique employee attendance date per organization; UTC-aware clock/break times with organization-local dates; effective-dated non-overlapping shift assignments; organization and optional branch holiday applicability; reviewed corrections retain before/after snapshots and actor/reason. Missing/holiday/weekend/leave statuses are derived and do not create fake attendance rows. |
| Leave (implemented) | `leave_types`, `leave_policies`, `leave_workflow_steps`, `leave_requests`, `leave_approvals`, `leave_approval_events`, `leave_approval_delegations`, `leave_balance_entries`, `leave_notifications` | Tenant-scoped types, entitlement/accrual policy, request dates and approvals; every decision and delegation retains actor/reason; balances are derived from uniquely keyed ledger entries; supporting documents use private storage. Approved leave is reflected in attendance without creating synthetic attendance records. |
| Payroll (implemented) | `salary_structures`, `employee_salaries`, `salary_revisions`, `allowance_types`, `employee_allowances`, `deduction_types`, `employee_deductions`, `statutory_rules`, `payroll_periods`, `payroll_runs`, `payroll_components`, `payslips`, `employee_loans`, `loan_repayments`, `payroll_approvals`, `payroll_payments`, `payroll_audit_logs` | Effective-dated tenant-owned salary and statutory configuration; immutable salary revisions and append-only loan/approval history; unique employee-period payroll runs; decimal gross/net/component amounts; private payslips; prepared bank schedules and reconciliation records. |
| Payroll | `payroll_runs`, `payroll_entries`, `payroll_components` | Strict role/object access; currency and period explicit; immutable finalized runs with controlled correction/void process; never expose payroll fields through general employee serializers. |
| People development | `performance_cycles`, `performance_reviews`, `training_courses`, `training_enrollments` | Restrict review visibility by participant and reviewer; track enrollment/completion evidence. |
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

## Open decisions before migrations

- Supported countries and payroll jurisdictions.
- Whether a person can belong to multiple organizations and how cross-tenant identity is represented.
- Employee-number generation and historical rehire policy.
- Data residency, retention, legal hold, and right-to-erasure requirements.
- Payroll currency precision, rounding, approval, finalization, and correction rules.
- File storage provider, encryption/key ownership, malware scanning, and retention.
- Whether PostgreSQL row-level security is adopted in addition to mandatory application-level tenant scoping.
