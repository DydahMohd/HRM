from django.db import migrations


PERMISSIONS = {
    "payroll.read.all": "View organization payroll records",
    "payroll.read.self": "View own payroll and payslips",
    "payroll.salary.read": "View employee salary records",
    "payroll.salary.manage": "Manage employee salary records",
    "payroll.manage": "Manage payroll configuration",
    "payroll.process": "Process payroll periods",
    "payroll.approve": "Approve payroll periods",
    "payroll.approve.all": "Approve any payroll approval stage",
    "payroll.lock": "Lock approved payroll periods",
    "payroll.dashboard.view": "View payroll dashboard",
}


ROLE_PERMISSIONS = {
    "super_administrator": set(PERMISSIONS),
    "hr_administrator": {
        "payroll.read.all", "payroll.salary.read", "payroll.salary.manage",
        "payroll.manage", "payroll.dashboard.view",
    },
    "hr_officer": {
        "payroll.read.all", "payroll.salary.read", "payroll.salary.manage",
        "payroll.manage", "payroll.dashboard.view",
    },
    "payroll_officer": {
        "payroll.read.all", "payroll.read.self", "payroll.salary.read",
        "payroll.manage", "payroll.process", "payroll.approve",
        "payroll.dashboard.view",
    },
    "finance_manager": {
        "payroll.read.all", "payroll.read.self", "payroll.salary.read",
        "payroll.process", "payroll.approve", "payroll.dashboard.view",
    },
    "authorized_approver": {
        "payroll.read.all", "payroll.read.self", "payroll.approve",
        "payroll.approve.all", "payroll.lock", "payroll.dashboard.view",
    },
    "department_manager": {"payroll.read.self"},
    "employee": {"payroll.read.self"},
}


ROLE_NAMES = {
    "payroll_officer": "Payroll Officer",
    "finance_manager": "Finance Manager",
    "authorized_approver": "Authorized Approver",
}


def seed(apps, schema_editor):
    Permission = apps.get_model("permissions", "Permission")
    Role = apps.get_model("permissions", "Role")
    RolePermission = apps.get_model("permissions", "RolePermission")
    database = schema_editor.connection.alias
    permissions = {
        code: Permission.objects.using(database).get_or_create(
            code=code,
            defaults={"name": name, "description": name},
        )[0]
        for code, name in PERMISSIONS.items()
    }
    for role_code, name in ROLE_NAMES.items():
        role, _created = Role.objects.using(database).get_or_create(
            code=role_code,
            defaults={"name": name, "is_system": True},
        )
        for permission_code in ROLE_PERMISSIONS[role_code]:
            RolePermission.objects.using(database).get_or_create(
                role_id=role.pk,
                permission_id=permissions[permission_code].pk,
            )
    for role_code, permission_codes in ROLE_PERMISSIONS.items():
        if role_code in ROLE_NAMES:
            continue
        role = Role.objects.using(database).filter(code=role_code).first()
        if not role:
            continue
        for permission_code in permission_codes:
            RolePermission.objects.using(database).get_or_create(
                role_id=role.pk,
                permission_id=permissions[permission_code].pk,
            )


class Migration(migrations.Migration):
    dependencies = [
        ("permissions", "0006_leave_permissions"),
    ]

    operations = [
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
