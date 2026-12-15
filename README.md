# SmartHR

SmartHR is an incrementally developed, multi-organization HR platform. The repository contains a React/TypeScript frontend and a Django REST Framework backend. Payroll is implemented for Tanzania Mainland and includes an extensible jurisdiction field for Zanzibar. Statutory rates remain unverified until a verified rule source is configured.

## Requirements

- Python 3.12+ (tested here with Python 3.14)
- Node.js 20+ and npm
- PostgreSQL 16+ for normal backend use
- Docker Compose (optional, for local PostgreSQL)

## Local setup (PowerShell)

1. Copy `.env.example` to `.env`. Replace `DJANGO_SECRET_KEY`, `EMPLOYEE_DATA_ENCRYPTION_KEY`, and `POSTGRES_PASSWORD`; make the password in `DATABASE_URL` match. Keep `.env` out of source control. Generate the encryption key as described in step 3.
2. Start PostgreSQL, either with your own service or:

   ```powershell
   docker compose up -d db
   ```

3. Create and install the backend environment:

   ```powershell
   py -3.14 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
   .\.venv\Scripts\python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

   Paste the generated Fernet key into `.env` as `EMPLOYEE_DATA_ENCRYPTION_KEY` before starting Django. Back it up securely: losing this key makes stored national identification numbers unreadable. Do not rotate or replace it without a planned data re-encryption migration.

   ```powershell
   .\.venv\Scripts\python.exe backend\manage.py migrate
   .\.venv\Scripts\python.exe backend\manage.py create_organization --name "Example Company" --slug example-company --admin-email admin@example.com
   .\.venv\Scripts\python.exe backend\manage.py runserver
   ```

   The organization command prompts for the initial administrator password without placing it in shell history. Migrations seed the six system roles and permissions.

4. In a separate terminal, install and start the frontend:

   ```powershell
   Set-Location frontend
   npm install
   npm run dev
   ```

   Open `http://localhost:5173`. Vite proxies `/api` requests to Django on port 8000. Sign in with the bootstrap administrator account and workspace slug.

## Configuration

Backend settings are read from environment variables (or the ignored root `.env` file):

| Variable | Purpose |
|---|---|
| `DJANGO_SECRET_KEY` | Required signing secret; generate a unique value and never commit it. |
| `EMPLOYEE_DATA_ENCRYPTION_KEY` | Required Fernet key for national identification numbers. Generate with the command above; back up securely and plan rotation before replacing it. |
| `PRIVATE_UPLOAD_ROOT` | Private upload directory (default: `backend/private_uploads`). Keep it outside public/static web roots and include it in protected backups. |
| `PERFORMANCE_MALWARE_SCANNER` | Optional Python import path to a callable that scans uploaded performance evidence and returns `True` for verified or `False` for rejected. Required scanning policies block downloads until verification succeeds. |
| `DJANGO_DEBUG` | Local-only debug mode; keep `false` in production. |
| `DATABASE_URL` | PostgreSQL DSN, e.g. `postgresql://user:password@localhost:5432/smarthr`. |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated hostnames. |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Comma-separated full origins used by browser CSRF checks. |
| `REFRESH_COOKIE_SECURE` | Set `true` for HTTPS production deployments. |
| `SECURE_SSL_REDIRECT` | Redirect HTTP to HTTPS; defaults to enabled outside development and tests. |
| `SECURE_HSTS_SECONDS`, `SECURE_HSTS_INCLUDE_SUBDOMAINS`, `SECURE_HSTS_PRELOAD` | Optional HSTS policy; enable only after verifying the HTTPS deployment and all affected subdomains. |
| `CORS_ALLOWED_ORIGINS` | Explicit origins only when frontend and API are deployed separately. |
| `FRONTEND_BASE_URL` | HTTPS base URL used to construct password-reset links. Required outside development and tests. |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`, `DEFAULT_FROM_EMAIL` | SMTP settings. `EMAIL_HOST` is required outside development and tests. With `DJANGO_DEBUG=true`, reset emails are printed by Django's console email backend. |
| `DB_CONN_MAX_AGE` | PostgreSQL persistent connection lifetime in seconds (default 60). |

Use a shared cache backend and centralized logs/metrics in multi-process production deployments. The default local-memory cache is not a distributed rate-limit store. HTTPS redirects are enabled by default when `DJANGO_DEBUG=false`; configure trusted proxy/TLS behavior deliberately when terminating HTTPS upstream, and enable HSTS only after verifying the HTTPS deployment.

## Migrations and tests

```powershell
.\.venv\Scripts\python.exe backend\manage.py makemigrations
.\.venv\Scripts\python.exe backend\manage.py migrate
.\.venv\Scripts\python.exe backend\manage.py test apps.accounts apps.employees apps.departments apps.attendance
.\.venv\Scripts\python.exe backend\manage.py makemigrations --check --dry-run
Set-Location frontend
npm test
npm run build
```

The backend test runner uses in-memory SQLite when `SMARTHR_TESTING=1`; normal application settings require PostgreSQL and reject non-PostgreSQL database URLs. Run migrations and integration checks against the target PostgreSQL version before deployment.

## Implemented foundation

- Organization-scoped Django models and UUID migrations for organizations/settings, users/memberships, roles/permissions, departments/positions, employee profiles and related records/contracts, and audit events.
- JWT login, refresh rotation, logout blacklisting, HttpOnly refresh cookies, CSRF enforcement, password-reset request/confirmation, and request throttling.
- Role-gated, tenant-scoped employee, department, position, audit, and database-backed dashboard APIs.
- Employee directory, registration/edit workflow, profile tabs, status history, contract creation/renewal, private document/photo uploads and authenticated downloads. National identification numbers are encrypted at rest; sensitive data and compensation are separately permission-gated.
- Contract-expiry notifications are created by `python backend\manage.py notify_expiring_contracts`; schedule this command daily in the deployment scheduler. Configure private file backups, access controls, retention, and malware scanning before production use.
- Organization administration includes organization profile settings, departments and reporting hierarchy, positions, salary-protected job grades, branches, work locations, employee allocation history, and an interactive searchable organization chart. HR Officers can manage workforce structure; organization-profile and grade salary data retain their administrator/compensation permission gates.
- Attendance includes server-timestamped self-service clock-in/out and breaks, timezone-aware day/night shift calculations, organization policies and effective-dated employee shift assignments, branch-aware recurring holidays, scoped dashboards/reports/CSV export, correction review with revision snapshots, and role-scoped attendance history. Missing attendance is derived for display and is never represented as a persisted record.
- Leave management includes configurable leave policies and approval workflows, applications, private supporting documents, an append-only balance ledger with idempotent accrual, leave calendars, notifications, reports, and approved-leave attendance integration. Statutory entitlements are not pre-populated; organizations must verify local legal requirements.
- Recruitment and onboarding include requisition approvals, vacancy publishing and a public careers API, candidate/application tracking, screening, interview scorecards, confidential offers, onboarding templates/tasks/private documents, transactional candidate-to-employee conversion, probation reviews, scoped dashboards/reports, and in-app notifications. Public duplicate applications receive a generic response; public endpoints are throttled. Configure a shared production cache for distributed throttling.
- Payroll includes effective-dated salary and statutory configuration, payroll processing and approvals, private PDF payslips, payment schedules, and reporting. Tanzania statutory rates are not claimed as verified; unverified rules block affected statutory calculations. See the API reference and payroll rule source/verification fields before production use.
- Performance management includes review cycles, cascading objectives, configurable KPIs and rating scales, employee/manager assessments with revision history, mapped competencies, threshold-protected 360 feedback, private evidence uploads, improvement plans, development recommendations, notifications, scoped dashboards, and CSV reports. Access is tenant- and employee-scope limited; anonymous feedback identities require a separate permission. See [performance management](docs/performance-management.md) for workflows and known limitations.
- Enterprise Reports & Analytics centralizes authorized workforce, attendance, leave, approved payroll, recruitment, performance, training, organization, and ESS aggregates, with validated filters, safe CSV/XLSX exports, custom report configurations, and in-app scheduled results. The super administrator role receives no report permissions by default. See [reports and analytics](docs/reports-analytics.md) for definitions, privacy scopes, endpoints, and scheduler setup.
- Phase 9 performance approvals run ordered, cycle-specific reviewer stages; the daily `python backend/manage.py process_performance_jobs` scheduler creates idempotent in-app reminders/escalations and applies evidence retention. Configure the scheduler and optional `PERFORMANCE_MALWARE_SCANNER` for production. Approved development recommendations feed a future training integration without creating enrollments. See [performance management](docs/performance-management.md) for analytics formulas, evidence policy, and production setup.
- Phase 10 Training & Development provides a scoped course catalogue, audited enrollment approvals, progress/completion tracking, certificates, scoped dashboard metrics, and an employee/admin frontend. Approved Phase 9 recommendations can be referenced without duplication. Schedule `python backend/manage.py process_training_jobs` daily for idempotent due-date reminders and overdue notices. See [training and development](docs/training-development.md) for permissions, formulas, and production configuration.
- Phase 11 Employee Self-Service (ESS) adds an employee-only workspace over existing HR records, profile change approvals, HR document/general requests, scoped announcements and acknowledgements, and unified in-app notifications. Payroll ESS data and payslips are limited to approved/locked runs. ESS does not duplicate module workflows; clocking, leave, performance, and training transactions use their existing endpoints. See [employee self-service](docs/employee-self-service.md) for permissions and known scope limits.
- Protected frontend routes, in-memory access-token handling with automatic refresh, sign-in/sign-out and password-reset screens, and the existing dashboard connected to live metrics.

No sample workforce metrics are seeded. Dashboard workforce history is empty until employment contracts exist. Attendance dashboard and report values come only from persisted records; missing attendance and approved leave statuses are derived and do not create synthetic attendance rows. See the [API reference](docs/api.md) for permissions, privacy scopes, and calculation behavior.

## API reference and design

- [API endpoints and permissions](docs/api.md)
- [Architecture and security decisions](docs/architecture.md)
- [Database design](docs/database-design.md)
- [Performance management](docs/performance-management.md)
