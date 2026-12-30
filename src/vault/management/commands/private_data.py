"""Offline maintenance. Never drop the source, copy sessions or print private fields."""

from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.core.management.color import no_style
from django.db import connections, transaction
from django.utils import timezone

from vault.fields import PrivateText
from vault.models import Account, Audit, Case, Consent, Mail, Preferences, Throttle, TrackedBet


def transfer():
    user = get_user_model()
    dest = settings.ACCOUNT_DB
    tables = set(connections["default"].introspection.table_names())
    if dest == "default" or "auth_user" not in tables or user.objects.using(dest).exists():
        raise CommandError("Require legacy source and a separate, empty account database.")
    if "vault_account" in tables and Account.objects.using("default").exists():
        raise CommandError("Already upgraded. Use an encrypted database restore for the private tables.")
    for row in user.objects.using("default").values().iterator():
        email = row.pop("email")
        name = f"{row.pop('first_name')} {row.pop('last_name')}".strip()
        owner = user.objects.using(dest).create(**row)
        Account.objects.using(dest).create(owner_id=owner.pk, email=email, display_name=name)
    for model in (Preferences, TrackedBet):
        source = "betting_" + model._meta.model_name
        if source not in tables:
            continue
        with connections["default"].cursor() as cur:
            cur.execute("SELECT * FROM " + connections["default"].ops.quote_name(source))
            columns = [d[0] for d in cur.description]
            for record in cur:
                row = dict(zip(columns, record, strict=True))
                when = row.pop("recorded_at", None)
                target = model.objects.using(dest).create(**row)
                if when:
                    model.objects.using(dest).filter(pk=target.pk).update(recorded_at=when)
    with connections[dest].cursor() as cur:
        for stmt in connections[dest].ops.sequence_reset_sql(no_style(), [user, Preferences, TrackedBet]):
            cur.execute(stmt)


def rotate():
    for model in (Account, Case, Mail):
        names = [f.name for f in model._meta.fields if isinstance(f, PrivateText)]
        for row in model.objects.select_for_update().iterator():
            row.save(update_fields=names)


def expire():
    now = timezone.now()
    Throttle.objects.filter(until__lt=now).delete()
    Mail.objects.filter(optional=False, created__lt=now - timedelta(hours=2)).delete()
    Mail.objects.filter(created__lt=now - timedelta(days=30)).delete()
    Case.objects.filter(created__lt=now - timedelta(days=365), resolved=True).delete()
    Consent.objects.filter(created__lt=now - timedelta(days=365)).delete()
    Audit.objects.filter(created__lt=now - timedelta(days=180)).delete()


class Command(BaseCommand):
    help = "Import from the pre-vault schema with writes stopped, rotate data keys, or apply retention"

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["import-legacy", "rotate", "expire"])

    @transaction.atomic(using=settings.ACCOUNT_DB)
    def handle(self, action, **kwargs):
        {"import-legacy": transfer, "rotate": rotate, "expire": expire}[action]()
        Audit.objects.create(action="maintenance-" + action)
        self.stdout.write("Completed " + action)
