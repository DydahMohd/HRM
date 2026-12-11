from django.db import migrations


PERMISSIONS = {
    "attendance.read.all": "View organization attendance",
    "attendance.read.team": "View direct-report attendance",
    "attendance.read.self": "View own attendance",
    "attendance.clock": "Record own attendance and breaks",
    "attendance.correction.create": "Submit own attendance corrections",
    "attendance.manage": "Manage attendance policies, shifts, and holidays",
    "attendance.correction.approve": "Review attendance corrections",
}

ROLE_PERMISSIONS = {
    "super_administrator": set(PERMISSIONS),
    "hr_administrator": set(PERMISSIONS),
    "hr_officer": set(PERMISSIONS),
    "department_manager": {
        "attendance.read.team",
        "attendance.read.self",
        "attendance.clock",
        "attendance.correction.create",
        "attendance.correction.approve",
    },
    "employee": {
        "attendance.read.self",
        "attendance.clock",
        "attendance.correction.create",
    },
}


def seed_attendance_permissions(apps, schema_editor):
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
        ("permissions", "0004_hr_organization_management"),
    ]

    operations = [
        migrations.RunPython(seed_attendance_permissions, migrations.RunPython.noop),
    ]
