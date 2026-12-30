"""Create new, development-only Compose credentials. Refuse to overwrite any existing environment."""

import base64
import os
import secrets
from pathlib import Path


def main():
    path = Path(__file__).resolve().parents[1] / ".env"
    values = {
        "DJANGO_SECRET_KEY": secrets.token_urlsafe(64),
        "DATA_KEYS": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
        "ALLOWED_HOSTS": "localhost,127.0.0.1",
        "POSTGRES_DB": "nfl_analysis",
        "POSTGRES_USER": "nfl",
        "ACCOUNT_DB_NAME": "accounts",
        "ACCOUNT_DB_USER": "members",
        "ENVIRONMENT": "development",
    }
    for key in ["POSTGRES_PASSWORD", "DB_ADMIN_PASSWORD", "ACCOUNT_DB_PASSWORD", "ACCOUNT_ADMIN_PASSWORD"]:
        values[key] = secrets.token_urlsafe(32)
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as env:
        for key, value in values.items():
            env.write(f"{key}={value}\n")
    print("Created local .env. Keep it private and keep its keys with the matching database.")


if __name__ == "__main__":
    main()
