from django.db import migrations


PERMISSIONS = {
    "employee.read.contact": "View employee work email and phone",
    "employee.documents.read": "View and download permitted employee documents",
    "employee.documents.manage": "Upload employee documents and manage secure access",
    "employee.contracts.read": "View employee employment contracts",
    "employee.contracts.manage": "Create and renew employment contracts",
    "employee.status.manage": "Record employment status changes",
    "employee.history.read": "View employee employment history",
    "employee.compensation.manage": "View and update employee compensation",
    "employee.photo.manage": "Upload employee profile photos",
}

ROLE_PERMISSIONS = {
    "super_administrator": set(PERMISSIONS),
    "hr_administrator": set(PERMISSIONS),
    "hr_officer": {
        "employee.read.contact",
        "employee.documents.read",
        "employee.documents.manage",
        "employee.contracts.read",
        "employee.contracts.manage",
        "employee.status.manage",
        "employee.history.read",
        "employee.photo.manage",
    },
    "department_manager": {
        "employee.read.contact",
        "employee.contracts.read",
        "employee.history.read",
    },
    "employee": {
        "employee.read.contact",
        "employee.documents.read",
        "employee.contracts.read",
        "employee.history.read",
    },
}


def add_employee_management_permissions(apps, schema_editor):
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
        ("permissions", "0002_seed_initial_roles"),
    ]

    operations = [
        migrations.RunPython(add_employee_management_permissions, migrations.RunPython.noop),
    ]
