from django.apps import AppConfig


class EssConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.ess"
    label = "ess"
    verbose_name = "Employee Self-Service"
