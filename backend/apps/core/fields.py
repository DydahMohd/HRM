from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class EncryptedCharField(models.TextField):
    description = "A text field encrypted at rest using Fernet."

    def _fernet(self):
        key = getattr(settings, "EMPLOYEE_DATA_ENCRYPTION_KEY", None)
        if not key:
            raise RuntimeError("EMPLOYEE_DATA_ENCRYPTION_KEY is required to access encrypted employee data.")
        return Fernet(key.encode("ascii") if isinstance(key, str) else key)

    def from_db_value(self, value, expression, connection):
        if value is None or value == "":
            return value
        if not value.startswith("fernet$"):
            return value
        try:
            return self._fernet().decrypt(value[7:].encode("ascii")).decode("utf-8")
        except (InvalidToken, UnicodeDecodeError, ValueError) as exc:
            raise ValidationError("Encrypted employee data could not be decrypted.") from exc

    def to_python(self, value):
        if value is None or value == "":
            return value
        if isinstance(value, str) and value.startswith("fernet$"):
            try:
                return self._fernet().decrypt(value[7:].encode("ascii")).decode("utf-8")
            except (InvalidToken, UnicodeDecodeError, ValueError) as exc:
                raise ValidationError("Encrypted employee data could not be decrypted.") from exc
        return value

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        if value is None or value == "":
            return value
        return "fernet$" + self._fernet().encrypt(value.encode("utf-8")).decode("ascii")
