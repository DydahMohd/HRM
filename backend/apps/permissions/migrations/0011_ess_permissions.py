from django.db import migrations


PERMISSIONS = {
    "ess.access": "Access employee self-service records",
    "ess.manage": "Review employee self-service requests and publish announcements",
}
ROLE_PERMISSIONS = {
    "hr_administrator": {"ess.access", "ess.manage"},
    "hr_officer": {"ess.access", "ess.manage"},
    "employee": {"ess.access"},
    "department_manager": {"ess.access"},
}


def seed(apps, schema_editor):
    Permission = apps.get_model("permissions", "Permission")
    Role = apps.get_model("permissions", "Role")
    RolePermission = apps.get_model("permissions", "RolePermission")
    db = schema_editor.connection.alias
    permissions = {code: Permission.objects.using(db).get_or_create(code=code, defaults={"name": label, "description": label})[0] for code, label in PERMISSIONS.items()}
    for role_code, codes in ROLE_PERMISSIONS.items():
        role = Role.objects.using(db).filter(code=role_code).first()
        if role:
            for code in codes:
                RolePermission.objects.using(db).get_or_create(role_id=role.pk, permission_id=permissions[code].pk)


class Migration(migrations.Migration):
    dependencies = [("permissions", "0010_training_permissions")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
