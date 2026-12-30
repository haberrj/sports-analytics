import json
import logging
import time
import uuid
from datetime import timedelta
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import logout
from django.core import signing
from django.db import DatabaseError
from django.db.models import F
from django.http import HttpResponse
from django.utils import timezone
from django.utils.crypto import salted_hmac

from portal.models import DailyCount, Flag
from vault.models import Consent
from vault.services import account, audit, limited

POLICY = "2026-12-30.1"
ESSENTIAL = "sa_choices"
log = logging.getLogger("portal")


def enabled(key, profile=None):
    if settings.FEATURES.get(key) is not True:
        return False
    flag = Flag.objects.filter(key=key).first()
    if not flag:
        return True
    bucket = (
        int(salted_hmac("rollout", f"{key}-{profile.subject if profile else 'anonymous'}").hexdigest()[:8], 16) % 100
    )
    return flag.enabled and bucket < flag.percent


def signed(request, key):
    try:
        return signing.loads(request.COOKIES.get(key, ""), salt=key, max_age=15552000)
    except signing.BadSignature:
        return {}


def set_choice(response, key, value):
    response.set_cookie(
        key,
        signing.dumps(value, salt=key),
        max_age=15552000,
        httponly=True,
        secure=settings.SESSION_COOKIE_SECURE,
        samesite="Lax",
    )


def choices(request):
    if hasattr(request, "choices"):
        return request.choices
    data = signed(request, ESSENTIAL)
    record = None
    if data.get("v") == POLICY:
        record = Consent.objects.filter(visitor=data["id"], version=POLICY).order_by("-pk").first()
        if record and record.owner_id and record.owner_id != request.user.pk:
            record = None
        if record and request.user.is_authenticated:
            record = Consent.objects.filter(owner=request.user, version=POLICY).order_by("-pk").first() or record
    request.choices = record
    return record


def eligible(request):
    p = request.profile
    ack = signed(request, "sa_safety")
    if p:
        if not p.acknowledged_at or p.acknowledged_at < timezone.now() - timedelta(days=180):
            return False
        ack = {"v": p.acknowledged, "region": p.region}
    return (
        ack.get("v") == POLICY
        and ack.get("region") in settings.REGIONS
        and bool(ack.get("region"))
        and (settings.LEGAL_READY or not settings.PRODUCTION)
        and not (p and p.hide_odds)
    )


def external_allowed(request):
    return (
        eligible(request)
        and settings.LEGAL_READY
        and request.profile
        and not request.profile.hide_links
        and enabled("links", request.profile)
    )


def ad(request):
    cfg = settings.AD_CONFIG
    if (
        settings.LEGAL_READY
        and eligible(request)
        and enabled("ads", request.profile)
        and choices(request)
        and choices(request).advertising
        and not (request.profile and request.profile.paid)
        and cfg.get("approved") is True
    ):
        return str(cfg.get("text", ""))[:160]


class Boundary:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        started = time.monotonic()
        trace = uuid.uuid4().hex
        response = self.get_response(request)
        ms = int(1000 * (time.monotonic() - started))
        route = getattr(request.resolver_match, "url_name", None)
        response["X-Request-ID"] = trace
        response["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        style = "'self'" if not request.path.startswith("/admin/") else "'self' 'unsafe-inline'"
        response["Content-Security-Policy"] = (
            f"default-src 'self'; style-src {style}; img-src 'self' data:; frame-ancestors 'none'; "
            "base-uri 'none'; object-src 'none'; form-action 'self' https://checkout.stripe.com https://billing.stripe.com"
        )
        response["Cache-Control"] = "private, no-store"
        if settings.PRODUCTION or response.status_code >= 500:
            log.log(
                logging.ERROR if response.status_code >= 500 else logging.INFO,
                json.dumps(
                    {"trace": trace, "route": route, "method": request.method, "ms": ms, "status": response.status_code}
                ),
            )
        if getattr(request, "choices", None) and request.choices.analytics:
            try:
                row, _ = DailyCount.objects.get_or_create(day=timezone.localdate())
                DailyCount.objects.filter(pk=row.pk).update(
                    views=F("views") + 1,
                    milliseconds=F("milliseconds") + ms,
                    errors=F("errors") + int(response.status_code >= 500),
                )
            except DatabaseError:
                pass
        return response


class Identity:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.profile = None
        if request.path == "/health/" or request.path.startswith(("/static/", "/billing/hook/")):
            return self.get_response(request)
        if request.user.is_authenticated:
            profile = account(request.user)
            if request.session.get("account_epoch", 0) != profile.epoch:
                logout(request)
            else:
                request.profile = profile
        if request.method == "POST":
            identity = request.META.get("REMOTE_ADDR", "")
            if settings.PRODUCTION and request.META.get("HTTP_CF_CONNECTING_IP"):
                identity = request.META["HTTP_CF_CONNECTING_IP"]
            if limited("post", identity, 100, 60):
                return HttpResponse("Too many requests. Please retry later.", status=429)
            if request.path in {"/admin/login/", "/accounts/login/", "/join/", "/recover/", "/resend/"}:
                if limited("identity", identity, 20) or limited(
                    "account", request.POST.get("username", "").casefold(), 8
                ):
                    return HttpResponse("Please wait before trying again.", status=429)
        if request.path.startswith("/admin/") and request.profile and request.user.is_staff:
            audit(request.profile, "admin." + request.method.lower())
        return self.get_response(request)


def safe_link(url):
    try:
        parts = urlsplit(url)
        return bool(
            parts.scheme == "https" and parts.hostname and not parts.username and not parts.password and "\\" not in url
        )
    except ValueError:
        return False
