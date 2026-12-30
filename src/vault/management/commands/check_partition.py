"""Prevent accidental production startup with legacy account tables or privileged roles."""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connections


class Command(BaseCommand):
    help = "Check that the databases are separated and production transport and roles are safe"

    def handle(self, **options):
        if settings.ACCOUNT_DB == "default":
            raise CommandError("Separate accounts database required")
        for alias in ("default", "accounts"):
            db = connections[alias]
            tables = set(db.introspection.table_names())
            private = {"auth_user", "django_session", "vault_account", "vault_trackedbet"}
            sports = {"games_game", "betting_oddssnapshot"}
            required, excluded = (sports, private) if alias == "default" else (private, sports)
            if not required <= tables or (excluded | {"betting_preferences", "betting_trackedbet"}) & tables:
                raise CommandError("Schema isolation failed. Follow the offline migration procedure before cutover.")
            if settings.PRODUCTION:
                with db.cursor() as cursor:
                    cursor.execute("SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()")
                    if not cursor.fetchone()[0]:
                        raise CommandError("Verified TLS required")
                    cursor.execute(
                        "SELECT rolsuper, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname=current_user"
                    )
                    if any(cursor.fetchone()):
                        raise CommandError("Privileged runtime role")
        self.stdout.write("Database separation verified")
