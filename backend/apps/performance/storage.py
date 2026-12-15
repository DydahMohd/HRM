from pathlib import PurePath
from uuid import uuid4

from apps.employees.storage import private_employee_storage


def performance_evidence_path(instance, filename):
    suffix = PurePath(filename.replace("\\", "/")).suffix.lower()
    return (
        f"organizations/{instance.organization_id}/performance/evidence/"
        f"{instance.pk}/{uuid4().hex}{suffix}"
    )
