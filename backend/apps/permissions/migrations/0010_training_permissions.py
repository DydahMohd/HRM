from django.db import migrations


PERMISSIONS = {
    "training.read": "View training records in permitted employee scope",
    "training.read.all": "View training records across the organization",
    "training.manage": "Manage training courses, enrollments, and certificates",
}

ROLE_PERMISSIONS = {
    "hr_administrator": set(PERMISSIONS),
    "hr_officer": set(PERMISSIONS),
    "department_manager": {"training.read"},
    "employee": {"training.read"},
}


def seed_training_permissions(apps, schema_editor):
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
        if role:
            for code in codes:
                RolePermission.objects.using(database).get_or_create(
                    role_id=role.pk, permission_id=permissions[code].pk
                )


class Migration(migrations.Migration):
    dependencies = [("permissions", "0009_performance_permissions")]
    operations = [migrations.RunPython(seed_training_permissions, migrations.RunPython.noop)]
