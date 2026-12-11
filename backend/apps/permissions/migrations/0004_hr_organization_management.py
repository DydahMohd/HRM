from django.db import migrations


def grant_hr_officer_department_management(apps, schema_editor):
    Permission = apps.get_model("permissions", "Permission")
    Role = apps.get_model("permissions", "Role")
    RolePermission = apps.get_model("permissions", "RolePermission")
    database = schema_editor.connection.alias

    permission = Permission.objects.using(database).get(code="department.manage")
    role = Role.objects.using(database).filter(code="hr_officer").first()
    if role:
        RolePermission.objects.using(database).get_or_create(
            role_id=role.pk,
            permission_id=permission.pk,
        )


class Migration(migrations.Migration):
    dependencies = [
        ("permissions", "0003_employee_management_permissions"),
    ]

    operations = [
        migrations.RunPython(grant_hr_officer_department_management, migrations.RunPython.noop),
    ]
