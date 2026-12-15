from django.db import migrations


PERMISSIONS = {
    "recruitment.read": "View recruitment records",
    "recruitment.manage": "Manage recruitment and onboarding",
    "recruitment.requisition.create": "Create department job requisitions",
    "recruitment.approve": "Approve recruitment workflow stages",
    "recruitment.approve.all": "Approve all recruitment workflow stages",
    "recruitment.salary.read": "View recruitment salary ranges and offers",
    "recruitment.salary.manage": "Create and issue salary offers",
}

ROLE_PERMISSIONS = {
    "super_administrator": set(PERMISSIONS),
    "hr_administrator": set(PERMISSIONS),
    "hr_officer": {
        "recruitment.read", "recruitment.manage", "recruitment.requisition.create",
        "recruitment.approve",
    },
    "recruitment_officer": {
        "recruitment.read", "recruitment.manage", "recruitment.requisition.create",
    },
    "department_manager": {
        "recruitment.read", "recruitment.requisition.create", "recruitment.approve",
    },
    "finance_manager": {
        "recruitment.read", "recruitment.approve", "recruitment.salary.read",
    },
    "authorized_approver": {
        "recruitment.read", "recruitment.approve", "recruitment.approve.all",
        "recruitment.salary.read",
    },
}


def seed_recruitment_permissions(apps, schema_editor):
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
    recruitment_role, _created = Role.objects.using(database).get_or_create(
        code="recruitment_officer",
        defaults={"name": "Recruitment Officer", "is_system": True},
    )
    for role_code, permission_codes in ROLE_PERMISSIONS.items():
        role = recruitment_role if role_code == "recruitment_officer" else (
            Role.objects.using(database).filter(code=role_code).first()
        )
        if role is None:
            continue
        for permission_code in permission_codes:
            RolePermission.objects.using(database).get_or_create(
                role_id=role.pk,
                permission_id=permissions[permission_code].pk,
            )


class Migration(migrations.Migration):
    dependencies = [
        ("permissions", "0007_payroll_permissions"),
    ]

    operations = [
        migrations.RunPython(seed_recruitment_permissions, migrations.RunPython.noop),
    ]
