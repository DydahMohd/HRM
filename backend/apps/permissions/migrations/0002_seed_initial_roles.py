from django.db import migrations


PERMISSIONS = {
    "dashboard.view": "View organization dashboard metrics",
    "employee.read.all": "View all employee records",
    "employee.read.basic": "View non-sensitive employee directory fields",
    "employee.read.team": "View direct-report employee records",
    "employee.read.self": "View the current user's own employee record",
    "employee.read.sensitive": "View employee contact, address, emergency, and document metadata",
    "employee.write": "Create and update employee records",
    "employee.deactivate": "Deactivate employee records",
    "department.read": "View departments and positions",
    "department.manage": "Create and update departments and positions",
    "user.manage": "Manage organization memberships",
    "organization.manage": "Manage organization configuration",
    "audit.read": "Read organization audit events",
}

ROLE_PERMISSIONS = {
    "super_administrator": set(PERMISSIONS),
    "hr_administrator": set(PERMISSIONS),
    "hr_officer": {
        "dashboard.view",
        "employee.read.all",
        "employee.read.sensitive",
        "employee.write",
        "department.read",
    },
    "finance_officer": {
        "dashboard.view",
        "employee.read.basic",
        "department.read",
    },
    "department_manager": {
        "dashboard.view",
        "employee.read.team",
        "department.read",
    },
    "employee": {
        "dashboard.view",
        "employee.read.self",
        "department.read",
    },
}

ROLE_NAMES = {
    "super_administrator": "Super Administrator",
    "hr_administrator": "HR Administrator",
    "hr_officer": "HR Officer",
    "finance_officer": "Finance Officer",
    "department_manager": "Department Manager",
    "employee": "Employee",
}


def seed_initial_roles(apps, schema_editor):
    Permission = apps.get_model("permissions", "Permission")
    Role = apps.get_model("permissions", "Role")
    RolePermission = apps.get_model("permissions", "RolePermission")

    permissions = {
        code: Permission.objects.using(schema_editor.connection.alias).get_or_create(
            code=code,
            defaults={"name": name, "description": name},
        )[0]
        for code, name in PERMISSIONS.items()
    }

    for code, name in ROLE_NAMES.items():
        role = Role.objects.using(schema_editor.connection.alias).get_or_create(
            code=code,
            defaults={"name": name, "is_system": True},
        )[0]
        for permission_code in ROLE_PERMISSIONS[code]:
            RolePermission.objects.using(schema_editor.connection.alias).get_or_create(
                role_id=role.pk,
                permission_id=permissions[permission_code].pk,
            )


class Migration(migrations.Migration):
    dependencies = [
        ("permissions", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(seed_initial_roles, migrations.RunPython.noop),
    ]
