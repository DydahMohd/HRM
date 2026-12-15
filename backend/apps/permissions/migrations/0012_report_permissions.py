from django.db import migrations

PERMISSIONS = {
    "reports.view_dashboard": "View analytics dashboard",
    "reports.view_workforce": "View workforce aggregates",
    "reports.view_workforce.all": "View organization-wide workforce aggregates",
    "reports.view_employee_details": "View identifiable employee reports",
    "reports.view_sensitive_demographics": "View sensitive demographic aggregates",
    "reports.view_attendance": "View attendance reports",
    "reports.view_leave": "View leave reports",
    "reports.view_payroll": "View approved payroll reports",
    "reports.view_recruitment": "View recruitment reports",
    "reports.view_recruitment.all": "View organization-wide recruitment reports",
    "reports.view_performance": "View performance reports",
    "reports.view_performance.ratings": "View performance rating details",
    "reports.view_training": "View training reports",
    "reports.export": "Export authorized reports",
    "reports.create_custom": "Create custom reports",
    "reports.manage_schedules": "Manage scheduled reports",
}
HR = set(PERMISSIONS)
ROLE_PERMISSIONS = {
    "hr_administrator": HR,
    "hr_officer": HR,
    "department_manager": {"reports.view_dashboard", "reports.view_workforce", "reports.view_employee_details", "reports.view_attendance", "reports.view_leave", "reports.view_performance", "reports.view_training", "reports.export", "reports.create_custom"},
    "finance_officer": {"reports.view_dashboard", "reports.view_payroll", "reports.export"},
    "finance_manager": {"reports.view_dashboard", "reports.view_payroll", "reports.export"},
    "payroll_officer": {"reports.view_dashboard", "reports.view_payroll", "reports.export"},
    "authorized_approver": {"reports.view_dashboard", "reports.view_payroll", "reports.view_performance"},
    "executive": {"reports.view_dashboard", "reports.view_workforce", "reports.view_attendance", "reports.view_leave", "reports.view_recruitment", "reports.view_performance", "reports.view_training", "reports.export"},
}

def seed(apps, schema_editor):
    Permission, Role, RolePermission = (apps.get_model("permissions", name) for name in ("Permission", "Role", "RolePermission"))
    db = schema_editor.connection.alias
    permissions = {code: Permission.objects.using(db).get_or_create(code=code, defaults={"name": label, "description": label})[0] for code, label in PERMISSIONS.items()}
    for role_code, codes in ROLE_PERMISSIONS.items():
        role = Role.objects.using(db).filter(code=role_code).first()
        if not role and role_code == "executive":
            role = Role.objects.using(db).create(code="executive", name="Executive")
        if role:
            for code in codes:
                RolePermission.objects.using(db).get_or_create(role_id=role.pk, permission_id=permissions[code].pk)

class Migration(migrations.Migration):
    dependencies = [("permissions", "0011_ess_permissions")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
