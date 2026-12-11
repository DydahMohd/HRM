from django.db import migrations


PERMISSIONS = {
    "leave.read.all": "View organization leave records",
    "leave.read.team": "View direct-report leave records",
    "leave.read.self": "View own leave records",
    "leave.apply": "Apply for leave and respond to clarification",
    "leave.approve.all": "Approve organization leave requests",
    "leave.approve.team": "Approve direct-report leave requests",
    "leave.manage": "Manage leave types and organization policy",
    "leave.workflow.manage": "Configure leave approval workflows",
    "leave.balance.adjust": "Record authorized leave balance adjustments",
    "leave.dashboard.view": "View the leave dashboard",
}

ROLE_PERMISSIONS = {
    "super_administrator": set(PERMISSIONS),
    "hr_administrator": set(PERMISSIONS),
    "hr_officer": set(PERMISSIONS),
    "department_manager": {
        "leave.read.team",
        "leave.read.self",
        "leave.apply",
        "leave.approve.team",
        "leave.dashboard.view",
    },
    "employee": {
        "leave.read.self",
        "leave.apply",
    },
}


def seed_leave_permissions(apps, schema_editor):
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

    for role_code, permission_codes in ROLE_PERMISSIONS.items():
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
        ("permissions", "0005_attendance_permissions"),
    ]

    operations = [
        migrations.RunPython(seed_leave_permissions, migrations.RunPython.noop),
    ]
