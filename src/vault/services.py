import uuid
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.crypto import salted_hmac

from vault.models import Account, Audit, Mail, Throttle

RISK = (
    "Avoid gambling. Addiction and financial loss are possible. No guaranteed results. "
    "Use independent judgment. Never chase losses or borrow to gamble. "
    "Verzichte auf Glücksspiel. Sucht und Geldverlust drohen. Keine Gewinnzusage. "
    "Triff eigene Entscheidungen. Jage Verlusten nie nach und spiele nie auf Kredit. "
    "https://www.check-dein-spiel.de/hilfe-fuer-spieler/"
)


def account(user):
    return Account.objects.get_or_create(owner=user)[0]


def audit(actor, action):
    Audit.objects.create(actor=actor.subject if actor else None, action=action)


def limited(scope, identity, limit, seconds=900):
    key = salted_hmac("throttle", scope + ":" + str(identity), algorithm="sha256").hexdigest()
    now = timezone.now()
    with transaction.atomic(using=settings.ACCOUNT_DB):
        row, _ = Throttle.objects.select_for_update().get_or_create(
            key=key, defaults={"until": now + timedelta(seconds=seconds)}
        )
        if row.until <= now:
            row.count = 0
            row.until = now + timedelta(seconds=seconds)
        row.count += 1
        row.save()
        return row.count > limit


def enqueue(profile, kind, body, optional=False, key=None):
    if optional and not (profile.inbox_updates or profile.email_updates):
        return
    return Mail.objects.get_or_create(
        dedup=key or str(uuid.uuid4()),
        defaults={
            "owner_id": profile.owner_id,
            "body": body,
            "kind": kind,
            "optional": optional,
            "send": bool(profile.email and (not optional or profile.email_updates and profile.verified)),
            "inbox": optional and profile.inbox_updates,
        },
    )[0]


def deliver():
    now = timezone.now()
    pending = Mail.objects.filter(send=True, sent=None, retry__lte=now, attempts__lt=6).order_by("retry")
    sent = 0
    for pk in list(pending.values_list("pk", flat=True)[:40]):
        with transaction.atomic(using=settings.ACCOUNT_DB):
            msg = pending.select_for_update(skip_locked=True).filter(pk=pk).first()
            if not msg:
                continue
            profile = Account.objects.get(owner_id=msg.owner_id)
            if not profile.email or (msg.optional and not (profile.email_updates and profile.verified)):
                msg.send = False
                msg.save()
                continue
            if (
                msg.optional
                and Mail.objects.filter(owner_id=msg.owner_id, optional=True, sent__gte=now - timedelta(days=1)).count()
                >= 3
            ):
                msg.retry = now + timedelta(hours=4)
                msg.save()
                continue
            link = ""
            if msg.optional:
                token = signing.dumps(str(profile.subject), salt="unsubscribe")
                link = f"{settings.PUBLIC_URL}/unsubscribe/{token}/"
            try:
                if not send_mail(
                    "Sports Analytics · " + msg.kind,
                    render_to_string(
                        "mail/delivery.txt", {"body": msg.body, "risk": RISK, "unsubscribe": link}
                    ).strip(),
                    settings.DEFAULT_FROM_EMAIL,
                    [profile.email],
                ):
                    raise OSError()
                msg.sent = now
                if not msg.optional:
                    msg.body = ""
                sent += 1
            except Exception:
                msg.attempts += 1
                msg.retry = now + timedelta(minutes=2**msg.attempts)
            msg.save()
    return sent
