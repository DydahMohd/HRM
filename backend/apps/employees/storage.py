from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class PrivateEmployeeStorage(FileSystemStorage):
    def __init__(self):
        super().__init__(location=settings.PRIVATE_UPLOAD_ROOT, base_url=None)


private_employee_storage = PrivateEmployeeStorage()
