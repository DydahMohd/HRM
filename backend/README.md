# Django backend

The Django project lives in `config/`; reusable boundaries are under `apps/` (`core`, `organizations`, `accounts`, `employees`, `departments`, `permissions`, and `audit`). The backend requires a configured PostgreSQL `DATABASE_URL`, `DJANGO_SECRET_KEY`, and `EMPLOYEE_DATA_ENCRYPTION_KEY` for normal use. `manage.py test apps` selects in-memory SQLite for portable tests and discovers the application suites.

See the root [installation instructions](../README.md) and [versioned API reference](../docs/api.md). Employee files use private filesystem storage by default; keep `PRIVATE_UPLOAD_ROOT` outside public/static web roots and protect it with filesystem ACLs and encrypted backups. Do not expose Django admin or raw document storage keys; employee access is governed by API permissions and organization-scoped querysets.

The leave module's tenant-scoped schema is installed with `python manage.py migrate`. Schedule `python manage.py process_leave_jobs` daily for idempotent accrual and in-app leave notifications; configure policies and verify statutory entitlements with local HR/legal reviewers before production use.

The payroll module is tenant-scoped and uses decimal calculations. No statutory Tanzanian rule is preloaded or verified. Configure and verify PAYE/pension/SDL/WCF rules before processing production payroll. API and calculation details are in `../docs/api.md` and `../docs/payroll-calculation.md`.
