# SmartHR Architecture

## Implemented foundation

SmartHR uses a same-repository, separately deployable frontend and backend:

- **Frontend:** React + TypeScript + Vite, Tailwind CSS, React Router, TanStack Query, Recharts, and Lucide React. Feature areas own their components and API types; shared layout and UI primitives live under `src/components`.
- **Backend:** Django + Django REST Framework, organized as bounded Django apps. PostgreSQL is the system of record. API endpoints are versioned under `/api/v1/`.
- **Authentication:** Five-minute JWT access tokens remain in frontend memory. Rotating eight-hour refresh tokens are stored in HttpOnly, SameSite=Lax cookies; cookie-changing endpoints require CSRF tokens. Refresh tokens are blacklisted at logout and after password reset. Access tokens are checked against the current password hash.
- **Tenancy:** Protected API requests validate the signed organization claim against an active membership. Querysets are scoped to that organization; models also validate that related tenant records share the same organization. Clients cannot choose tenant scope in employee writes.
- **RBAC:** System roles and permission codes are seeded by a data migration. Every protected view requires an active membership and an explicit role permission; employee lists are additionally scoped to all employees, direct reports, or the user's own record.
- **Employee privacy:** Employee identification numbers use a required Fernet key and are encrypted at rest. Compensation, personal details, contracts, and documents use separate backend permission gates. Employee documents/photos use private storage and authenticated downloads; CSV export uses the same scoped directory API.
- **Employee history:** Status, department, position, manager, branch, work-location, compensation, and contract changes create dated history records with an actor and reason where required. Updates cannot bypass the status transition endpoint.
- **Organization management:** Organization profile, departments, positions, job grades, branches, work locations, allocation history, and the interactive organization chart use tenant-scoped APIs and existing RBAC. Grade salary references and organization registration/TIN data are field-gated.
- **Operations:** Database migrations are committed with model changes. Background work (for example notifications and payroll runs) will use a task queue only when a real workflow requires it. Audit events are persisted, access controlled, and designed to avoid copying sensitive values unnecessarily.

## Dependency direction

```text
Browser UI -> feature API client -> versioned DRF API -> domain Django app -> PostgreSQL
                                             |-> authorization policy
                                             |-> audit event
```

Frontend features consume API contracts rather than importing backend assumptions. Backend domain apps own their data and business rules; cross-app access should use explicit services or well-defined model relationships rather than circular imports.

## Django app boundaries

`accounts` (identity and roles), `organizations` (tenant and configuration), `employees` (employee profile and employment), `departments`, `recruitment`, `onboarding`, `attendance`, `leave`, `payroll`, `performance`, `training`, `documents`, `assets`, `reporting`, `audit`, and `notifications`.

The initial app boundaries are implemented under `backend/apps/`. Keep project-wide settings, URL routing, and DRF configuration in `config/`. Employee flows are implemented in `employees`; future domain apps should be added with their first real models and APIs rather than as placeholders.

## Dashboard API contract (frontend expectation)

`GET /api/v1/dashboard/summary/?period=week|month|quarter`

```json
{
  "asOf": "2026-01-31T12:00:00Z",
  "metrics": {
    "totalEmployees": 0,
    "activeEmployees": 0,
    "employeesOnLeave": 0,
    "newHires": 0
  },
  "workforceTrend": [{ "period": "2026-01", "headcount": 0 }],
  "departmentDistribution": [{
    "departmentId": "department-id",
    "name": "Engineering",
    "employeeCount": 0
  }],
  "recentHires": [{
    "id": "employee-id",
    "name": "Employee name",
    "position": "Position title",
    "department": "Department name",
    "startDate": "2026-01-01"
  }]
}
```

The example shows response shape only, not seeded or real dashboard data. All metrics are calculated from tenant-scoped records. Workforce trend points require effective employment contract date ranges; without contracts, the API returns an empty trend. The frontend displays an error if the service is unreachable and never falls back to sample data.

## Security and privacy constraints

- Deny by default; evaluate organization, role, and object-level permission on every endpoint.
- Payroll, identity, and document access require explicit permission checks and audit events. Avoid returning unnecessary personal data in aggregate endpoints.
- Validate inputs server-side, use parameterized ORM access, enforce TLS, secure cookies/tokens, CSRF protections where applicable, and rate-limit authentication endpoints.
- Store secrets outside source control. Encrypt sensitive data at rest using managed infrastructure controls; define key rotation, backups, retention, and deletion policies before production.
- Do not log credentials, JWTs, payroll values, or document contents. Audit access and changes with actor, tenant, action, timestamp, and relevant record identifiers.

## Delivery sequence

1. Repository structure, architecture proposal, and dashboard UI/API contract.
2. Frontend design system and responsive dashboard.
3. Implemented: Django configuration, tenant-aware models/migrations, JWT authentication, RBAC, employee and dashboard APIs, and focused tests.
4. Implemented: employee directory and registration, profile details, status/employment history, contract lifecycle, private documents and photos, and expiry notifications.
5. Phase 5 has not started: invitations and role management, plus domain APIs for leave, attendance, and other HR modules.
6. Add each domain with migrations, request validation, tenant/RBAC tests, audit rules, and UI loading/error/empty states.
7. Security review, reporting validation, shared rate-limit cache, and operational hardening.
8. Production deployment, observability, backups, and recovery exercises.

## Technical risks and decisions

1. **Tenant isolation:** A missed scope filter can expose one customer's workforce to another. Add tenant constraints and cross-tenant negative tests to every domain endpoint; evaluate PostgreSQL row-level security only if its operational trade-offs are justified.
2. **Jurisdictional rules:** Payroll, leave, and attendance depend on country, employment type, collective agreements, and evolving law. Scope each jurisdiction explicitly; do not encode universal assumptions or claim compliance without domain review.
3. **Sensitive data and RBAC:** Role-only checks may be too coarse for payroll and employee documents. Define data classifications and field/object permissions with HR stakeholders; audit privileged access.
4. **Authentication lifecycle:** Token rotation/revocation and secure browser storage are implemented; MFA, account recovery operations, and production SMTP/shared-cache configuration remain.
5. **Reporting consistency:** Headcount, attendance, and payroll aggregates need defined effective-date/time-zone rules and indexes. Avoid dashboard queries that become unbounded as tenants grow.
6. **Migration and retention:** Employee history, payroll records, and audit trails have different correction and retention requirements. Plan immutable history/versioning and safe migration/backfill practices before workflows are introduced.
7. **PostgreSQL verification:** The local environment does not have a PostgreSQL service; backend tests run on in-memory SQLite. Run migration, constraint, and query checks against PostgreSQL before production.

## Testing strategy

Add backend model/service/API tests alongside each domain, including tenant isolation, authorization denial, validation, and audit behavior. Frontend tests should cover API success/error/empty states and responsive navigation. Run migration checks and the relevant test suites in CI; production readiness also requires dependency scanning, secret scanning, and backup/restore validation.
