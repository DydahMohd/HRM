from django.db import migrations


PERMISSIONS = {
    "performance.read": "View performance records in permitted employee scope",
    "performance.read.all": "View performance records across the organization",
    "performance.manage": "Manage performance cycles and records",
    "performance.review.all": "Review performance assessments across the organization",
    "performance.pip.approve": "Approve performance improvement plans",
    "performance.feedback.identity": "View identities for anonymous performance feedback",
}

ROLE_PERMISSIONS = {
    "hr_administrator": set(PERMISSIONS),
    "hr_officer": {"performance.read", "performance.read.all", "performance.manage", "performance.review.all", "performance.pip.approve"},
    "department_manager": {"performance.read"},
    "employee": {"performance.read"},
    "authorized_approver": {"performance.read", "performance.read.all", "performance.review.all", "performance.pip.approve"},
}


def seed_performance_permissions(apps, schema_editor):
    Permission = apps.get_model("permissions", "Permission")
    Role = apps.get_model("permissions", "Role")
    RolePermission = apps.get_model("permissions", "RolePermission")
    database = schema_editor.connection.alias
    permissions = {
        code: Permission.objects.using(database).get_or_create(
            code=code, defaults={"name": name, "description": name}
        )[0]
        for code, name in PERMISSIONS.items()
    }
    for role_code, codes in ROLE_PERMISSIONS.items():
        role = Role.objects.using(database).filter(code=role_code).first()
        if not role:
            continue
        for code in codes:
            RolePermission.objects.using(database).get_or_create(
                role_id=role.pk, permission_id=permissions[code].pk
            )


class Migration(migrations.Migration):
    dependencies = [
        ("permissions", "0008_recruitment_permissions"),
        ("performance", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(seed_performance_permissions, migrations.RunPython.noop),
    ]
