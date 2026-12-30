import base64
import hashlib

from cryptography.fernet import Fernet, MultiFernet
from django.conf import settings
from django.db import models


def keyring():
    keys = settings.DATA_KEYS or [base64.urlsafe_b64encode(hashlib.sha256(settings.SECRET_KEY.encode()).digest())]
    return MultiFernet([Fernet(key) for key in keys])


class PrivateText(models.TextField):
    """Encrypt nonempty values, including values written through bulk operations."""

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        return keyring().encrypt(value.encode()).decode() if value else value

    def from_db_value(self, value, expression, connection):
        return keyring().decrypt(value.encode()).decode() if value else value
