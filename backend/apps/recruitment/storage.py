from pathlib import PurePath
from uuid import uuid4

from apps.employees.storage import private_employee_storage


def candidate_document_path(instance, filename):
    suffix = PurePath(filename.replace("\\", "/")).suffix.lower()
    return (
        f"organizations/{instance.organization_id}/recruitment/"
        f"applications/{instance.pk}/{uuid4().hex}{suffix}"
    )


def onboarding_document_path(instance, filename):
    suffix = PurePath(filename.replace("\\", "/")).suffix.lower()
    return (
        f"organizations/{instance.organization_id}/recruitment/"
        f"onboarding/{instance.onboarding_id}/{uuid4().hex}{suffix}"
    )
