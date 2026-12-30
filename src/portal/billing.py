"""Hosted billing. Only signed server events can grant access."""

import os
from datetime import UTC, datetime

import stripe
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from portal.guard import eligible, enabled
from vault.models import Account, Receipt
from vault.services import audit, limited


def plans(request):
    if not (
        settings.LEGAL_READY
        and enabled("billing", request.profile)
        and os.getenv("STRIPE_SECRET_KEY")
        and os.getenv("STRIPE_WEBHOOK_SECRET")
        and os.getenv("PAYMENT_APPROVED") == "true"
        and eligible(request)
    ):
        return {}
    return {k: v for k, v in settings.PLANS.items() if v.get("approved") is True and v.get("price") and v.get("label")}


def pricing(request):
    return render(request, "pricing.html", {"plans": plans(request)})


@login_required
@require_POST
@transaction.atomic(using=settings.ACCOUNT_DB)
def checkout(request):
    profile = Account.objects.select_for_update().get(owner=request.user)
    tier = request.POST.get("tier")
    if tier not in plans(request) or not profile.verified or not profile.email:
        raise Http404
    if profile.state in {"active", "trialing", "past_due", "unpaid", "incomplete", "paused"}:
        return redirect("pricing")
    if limited("checkout", profile.subject, 4):
        return HttpResponse(status=429)
    plan = settings.PLANS[tier]
    key = os.environ["STRIPE_SECRET_KEY"]
    metadata = {"subject": str(profile.subject)}
    try:
        if not profile.customer:
            profile.customer = stripe.Customer.create(
                email=profile.email, metadata=metadata, api_key=key, idempotency_key=f"customer:{profile.subject}"
            ).id
            profile.save(update_fields=["customer"])
        if profile.checkout:
            old = stripe.checkout.Session.retrieve(profile.checkout, api_key=key)
            if old.status == "open":
                return redirect(old.url)
            if old.status == "complete" and profile.state != "canceled":
                return redirect("pricing")
        kwargs = {
            "mode": "subscription",
            "customer": profile.customer,
            "line_items": [{"price": plan["price"], "quantity": 1}],
            "success_url": settings.PUBLIC_URL + "/plans/",
            "cancel_url": settings.PUBLIC_URL + "/plans/",
            "client_reference_id": str(profile.subject),
            "subscription_data": {"metadata": metadata},
            "idempotency_key": f"checkout:{profile.subject}:{tier}:{int(timezone.now().timestamp()) // 900}",
        }
        if profile.referral and plan.get("referral_coupon"):
            kwargs["discounts"] = [{"coupon": plan["referral_coupon"]}]
        elif plan.get("promotions"):
            kwargs["allow_promotion_codes"] = True
        session = stripe.checkout.Session.create(api_key=key, **kwargs)
    except stripe.StripeError:
        return HttpResponse("Billing is temporarily unavailable.", status=503)
    profile.checkout = session.id
    profile.save(update_fields=["checkout"])
    audit(profile, "checkout")
    return redirect(session.url)


@login_required
@require_POST
def manage(request):
    p = request.profile
    if not p.customer or not os.getenv("STRIPE_SECRET_KEY"):
        raise Http404
    if limited("billing", p.subject, 10):
        return HttpResponse(status=429)
    try:
        session = stripe.billing_portal.Session.create(
            customer=p.customer, return_url=settings.PUBLIC_URL + "/plans/", api_key=os.environ["STRIPE_SECRET_KEY"]
        )
    except stripe.StripeError:
        return HttpResponse("Billing is temporarily unavailable.", status=503)
    audit(p, "billing-portal")
    return redirect(session.url)


@transaction.atomic(using=settings.ACCOUNT_DB)
def apply_event(event):
    kind = event["type"]
    data = event["data"]["object"]
    invoices = {"invoice.paid", "charge.refunded"}
    if kind not in invoices and kind not in {
        "customer.subscription.created",
        "customer.subscription.updated",
        "customer.subscription.deleted",
        "customer.subscription.paused",
        "customer.subscription.resumed",
    }:
        return
    amount = int(data.get("amount_paid", 0)) if kind == "invoice.paid" else 0
    if kind == "charge.refunded":
        previous = event["data"].get("previous_attributes", {}).get("amount_refunded", 0)
        amount = -max(0, int(data["amount_refunded"]) - int(previous))
    _, first = Receipt.objects.get_or_create(
        event=event["id"], defaults={"kind": kind, "amount": amount, "currency": data.get("currency", "")}
    )
    if not first or kind in invoices:
        return
    subject = data.get("metadata", {}).get("subject")
    if not subject:
        return
    p = Account.objects.select_for_update().filter(subject=subject).first()
    if not p or not p.customer or p.customer != data["customer"]:
        return
    if p.billing_time > event["created"] or (
        p.subscription and p.subscription != data["id"] and kind != "customer.subscription.created"
    ):
        return
    if p.state == "canceled" and p.subscription == data["id"]:
        return
    p.subscription = data["id"]
    p.billing_time = event["created"]
    p.state = "canceled" if kind.endswith("deleted") else data["status"]
    p.cancel_pending = bool(data.get("cancel_at_period_end"))
    p.tier = "free"
    p.paid_until = None
    items = data.get("items", {}).get("data", [])
    for item in items:
        for tier, plan in settings.PLANS.items():
            if (
                plan.get("approved") is True
                and item["price"]["id"] == plan["price"]
                and p.state in ("active", "trialing")
            ):
                end = item.get("current_period_end") or data.get("current_period_end")
                if end:
                    p.tier = tier
                    p.paid_until = datetime.fromtimestamp(end, UTC)
    p.save()
    audit(p, "billing-" + p.state)


@csrf_exempt
@require_POST
def hook(request):
    secret = os.getenv("STRIPE_WEBHOOK_SECRET")
    if not secret:
        raise Http404
    try:
        event = stripe.Webhook.construct_event(
            request.body, request.headers.get("Stripe-Signature", ""), secret, tolerance=300
        )
        if bool(event["livemode"]) != (os.getenv("STRIPE_LIVE") == "true"):
            return HttpResponseBadRequest()
        import json

        apply_event(json.loads(request.body))
    except (ValidationError, ValueError, TypeError, KeyError, stripe.SignatureVerificationError):
        return HttpResponseBadRequest()
    return HttpResponse(status=204)
