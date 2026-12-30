import time
import uuid

import pyotp
from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import AuthenticationForm, SetPasswordForm, UserCreationForm
from django.contrib.auth.signals import user_logged_in
from django.contrib.auth.tokens import default_token_generator
from django.core import signing
from django.db import transaction
from django.dispatch import receiver
from django.http import Http404, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from portal.guard import ESSENTIAL, POLICY, choices, set_choice, signed
from teams.models import Team
from vault.fields import keyring
from vault.models import Account, Audit, Bulletin, Case, Consent, Mail, Preferences, Proposal, TrackedBet
from vault.services import account, audit, enqueue, limited

AVATARS = [("", "Initials"), ("field", "Field"), ("ice", "Ice"), ("sun", "Sun")]
THEMES = [("system", "System"), ("dark", "Dark"), ("light", "Light")]


def otp(profile, code):
    if not profile.mfa_secret:
        return True
    counter = int(time.time()) // 30
    if not pyotp.TOTP(profile.mfa_secret).verify(code or ""):
        return False
    return Account.objects.filter(pk=profile.pk, last_code__lt=counter).update(last_code=counter) == 1


class Login(AuthenticationForm):
    code = forms.CharField(label="Authenticator code if enabled", required=False, max_length=6)

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        profile = account(user)
        if profile.email and not profile.verified:
            raise forms.ValidationError("Verify your email before signing in.")
        if not otp(profile, self.cleaned_data.get("code")):
            raise forms.ValidationError("Check your authenticator code.")


class StaffLogin(Login):
    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not user.is_staff:
            raise forms.ValidationError("Staff access required.")


@receiver(user_logged_in)
def session_stamp(sender, request, user, **kwargs):
    if request:
        p = account(user)
        request.session["account_epoch"] = p.epoch
        audit(p, "sign-in")


class Join(UserCreationForm):
    email = forms.EmailField()
    terms = forms.BooleanField(label="I have read the terms, privacy notice and risk warnings.")
    referral = forms.UUIDField(required=False, label="Referral code (optional)")
    website = forms.CharField(required=False, widget=forms.HiddenInput)

    def clean_website(self):
        if self.cleaned_data["website"]:
            raise forms.ValidationError("Invalid submission.")
        return ""


def send_link(profile, kind):
    token = default_token_generator.make_token(profile.owner)
    proof = signing.dumps([str(profile.subject), token], salt=kind)
    path = f"{settings.PUBLIC_URL}/confirm/{kind}/{proof}/"
    message = "Verify your address" if kind == "verify" else "Reset your password"
    Mail.objects.filter(owner=profile.owner, kind=kind, sent=None).delete()
    enqueue(profile, kind, render_to_string("mail/account.txt", {"message": message, "link": path}).strip())


def page(request, title, form, label="Save", **kwargs):
    return render(request, "form.html", dict(title=title, form=form, label=label, **kwargs))


@transaction.atomic(using=settings.ACCOUNT_DB)
@sensitive_post_parameters()
def join(request):
    if settings.PRODUCTION and not settings.LEGAL_READY:
        raise Http404
    form = Join(request.POST if request.method == "POST" else None)
    if form.is_valid():
        user = form.save(commit=False)
        user.email = ""
        user.save()
        p = account(user)
        p.email = form.cleaned_data["email"]
        ref = form.cleaned_data.get("referral")
        if ref and Account.objects.filter(subject=ref, verified=True).exists():
            p.referral = ref
        p.save()
        audit(p, "join-" + POLICY)
        send_link(p, "verify")
        messages.success(request, "Check your inbox to verify your account.")
        return redirect("login")
    return page(request, "Create account", form, "Register")


class Username(forms.Form):
    username = forms.CharField(max_length=150)


def request_link(request):
    form = Username(request.POST if request.method == "POST" else None)
    if form.is_valid():
        p = Account.objects.filter(owner__username=form.cleaned_data["username"], owner__is_active=True).first()
        if p and p.email:
            send_link(p, "reset" if p.verified else "verify")
        messages.success(request, "If a matching account exists, we’ll email a link.")
        return redirect("login")
    return page(request, "Password reset or verification", form, "Request email")


@transaction.atomic(using=settings.ACCOUNT_DB)
@sensitive_post_parameters()
def confirm(request, kind, proof):
    if kind not in ("verify", "reset"):
        raise Http404
    try:
        subject, token = signing.loads(proof, salt=kind, max_age=3600)
    except signing.BadSignature:
        return HttpResponseBadRequest("Expired or invalid link.")
    p = get_object_or_404(Account.objects.select_related("owner").select_for_update(), subject=subject)
    if not default_token_generator.check_token(p.owner, token) or p.verified != (kind == "reset"):
        return HttpResponseBadRequest("Expired or invalid link.")
    form = (
        SetPasswordForm(p.owner, request.POST if request.method == "POST" else None)
        if p.verified
        else forms.Form(request.POST if request.method == "POST" else None)
    )
    if form.is_valid():
        if p.verified:
            form.save()
        p.verified = True
        p.epoch += 1
        p.save()
        audit(p, kind)
        messages.success(request, "Account updated. Sign in to continue.")
        return redirect("login")
    return page(request, "Reset password" if p.verified else "Confirm email address", form, "Confirm")


class ProfileForm(forms.Form):
    display_name = forms.CharField(max_length=60, required=False)
    avatar = forms.ChoiceField(choices=AVATARS)
    theme = forms.ChoiceField(choices=THEMES)
    language = forms.ChoiceField(choices=[("en", "English"), ("de", "Deutsch · Sicherheitshinweise")])
    leagues = forms.MultipleChoiceField(
        choices=[(s, s) for s in settings.LEAGUES], required=False, widget=forms.CheckboxSelectMultiple
    )
    teams = forms.ModelMultipleChoiceField(
        queryset=Team.objects.filter(active=True).order_by("city", "name"), required=False
    )
    hide_odds = forms.BooleanField(required=False, label="Hide odds and tracking actions")
    hide_links = forms.BooleanField(required=False, label="Hide external sportsbook links")
    email_updates = forms.BooleanField(required=False, label="Receive favorite team news by email")
    inbox_updates = forms.BooleanField(required=False, label="Receive updates in my inbox")


@login_required
def profile(request):
    p = request.profile
    form = ProfileForm(
        request.POST if request.method == "POST" else None, initial={k: getattr(p, k) for k in ProfileForm.base_fields}
    )
    if form.is_valid():
        values = form.cleaned_data
        values["teams"] = list(values["teams"].values_list("pk", flat=True))
        Account.objects.filter(pk=p.pk).update(**values)
        if not values["email_updates"]:
            Mail.objects.filter(owner=request.user, optional=True, sent=None).update(send=False)
        audit(p, "preferences")
        messages.success(request, "Your profile was saved.")
        return redirect("profile")
    return render(
        request,
        "profile.html",
        {"form": form, "inbox": Mail.objects.filter(owner=request.user, inbox=True).order_by("-created")[:15]},
    )


@require_POST
def theme(request):
    mode = request.POST.get("theme")
    if mode not in dict(THEMES):
        return HttpResponseBadRequest()
    if request.profile:
        Account.objects.filter(pk=request.profile.pk).update(theme=mode)
    from django.utils.http import url_has_allowed_host_and_scheme

    target = request.POST.get("next", "/")
    response = redirect(
        target if target.startswith("/") and url_has_allowed_host_and_scheme(target, {request.get_host()}) else "/"
    )
    set_choice(response, "sa_theme", {"mode": mode})
    return response


class Security(forms.Form):
    password = forms.CharField(widget=forms.PasswordInput)
    code = forms.CharField(required=False, max_length=6, label="Current authenticator code")
    email = forms.EmailField(required=False, label="New email (only needed for changes)")
    action = forms.ChoiceField(
        choices=[
            ("revoke", "Sign out all sessions"),
            ("email", "Change email"),
            ("enable", "Enable authenticator"),
            ("disable", "Disable authenticator"),
            ("delete", "Permanently delete account"),
        ]
    )
    confirm = forms.CharField(required=False, label="Type DELETE to confirm deletion")


@login_required
@sensitive_post_parameters()
@transaction.atomic(using=settings.ACCOUNT_DB)
def security(request):
    p = Account.objects.select_for_update().get(owner=request.user)
    form = Security(request.POST if request.method == "POST" else None)
    setup = None
    if not p.mfa_secret:
        if "setup_key" not in request.session:
            request.session["setup_key"] = keyring().encrypt(pyotp.random_base32().encode()).decode()
        setup = keyring().decrypt(request.session["setup_key"].encode()).decode()
    if form.is_valid():
        d = form.cleaned_data
        action = d["action"]
        if (
            limited("security", p.subject, 10)
            or not request.user.check_password(d["password"])
            or not otp(p, d["code"])
        ):
            form.add_error(None, "Check credentials or try later.")
        elif action == "enable" and (p.mfa_secret or not pyotp.TOTP(setup).verify(d["code"])):
            form.add_error("code", "Use the code from the new authenticator.")
        elif action == "email" and not d["email"]:
            form.add_error("email", "Enter the new address.")
        elif action == "delete" and (
            p.state in {"active", "trialing", "past_due", "unpaid", "incomplete", "paused"} or d["confirm"] != "DELETE"
        ):
            form.add_error("confirm", "Cancel any active subscription and type DELETE. Contact support for assistance.")
        else:
            p.refresh_from_db()
            if action == "delete":
                user = request.user
                logout(request)
                Audit.objects.filter(actor=p.subject).update(actor=None)
                Account.objects.filter(referral=p.subject).update(referral=None)
                user.delete()
                return redirect("home")
            if action == "enable":
                p.mfa_secret = setup
                p.last_code = int(time.time()) // 30
            if action == "disable":
                p.mfa_secret = ""
            if action == "email":
                p.email = d["email"]
                p.verified = False
                # Invalidate outstanding Django reset links without changing the password.
                request.user.last_login = timezone.now()
                request.user.save(update_fields=["last_login"])
                send_link(p, "verify")
            p.epoch += 1
            p.save()
            audit(p, "security-" + action)
            logout(request)
            return redirect("login")
    return page(
        request,
        "Security and account",
        form,
        "Apply and sign out",
        setup=setup,
    )


class Safety(forms.Form):
    region = forms.ChoiceField(choices=[])
    adult = forms.BooleanField(label="I am 18 or older and meet the minimum age in my location.")
    understand = forms.BooleanField(
        label="I understand the risks and choose to see price comparisons. I retain my statutory rights."
    )


def safety(request):
    form = Safety(request.POST if request.method == "POST" else None)
    form.fields["region"].choices = [("", "Choose your current country")] + [(c, c) for c in settings.REGIONS if c]
    p = request.profile
    response = redirect("home")
    if request.method == "POST" and request.POST.get("withdraw"):
        if p:
            Account.objects.filter(pk=p.pk).update(acknowledged="", region="", acknowledged_at=None, hide_odds=True)
        response.delete_cookie("sa_safety")
        return response
    if form.is_valid() and (settings.LEGAL_READY or not settings.PRODUCTION):
        region = form.cleaned_data["region"]
        if p:
            Account.objects.filter(pk=p.pk).update(
                region=region, acknowledged=POLICY, acknowledged_at=timezone.now(), hide_odds=False
            )
            audit(p, "safety-" + POLICY)
        else:
            set_choice(response, "sa_safety", {"region": region, "v": POLICY})
        return response
    return page(request, "Safer use", form, "Acknowledge", safety=True)


def consent(request):
    if request.method == "POST":
        choice = request.POST.get("choice")
        if choice not in {"all", "none", "custom"}:
            return HttpResponseBadRequest()
        visitor = signed(request, ESSENTIAL).get("id") or str(uuid.uuid4())
        Consent.objects.create(
            visitor=visitor,
            owner=request.user if request.profile else None,
            version=POLICY,
            analytics=choice == "all" or choice == "custom" and "analytics" in request.POST,
            advertising=choice == "all" or choice == "custom" and "advertising" in request.POST,
        )
        response = redirect("cookies")
        set_choice(response, ESSENTIAL, {"v": POLICY, "id": visitor})
        return response
    return render(request, "cookies.html", {"consent": choices(request)})


@login_required
@require_POST
def export(request):
    p = request.profile
    audit(p, "data-export")
    data = {
        "username": request.user.username,
        "joined": request.user.date_joined,
        "last_login": request.user.last_login,
        "account": Account.objects.filter(pk=p.pk)
        .values(
            *[
                f.name
                for f in Account._meta.fields
                if f.name not in {"mfa_secret", "epoch", "last_code", "checkout", "id", "owner"}
            ]
        )
        .get(),
        "audit": list(Audit.objects.filter(actor=p.subject).values("action", "created")),
        "votes": list(request.user.proposal_set.values_list("title", flat=True)),
    }
    for model in [Preferences, TrackedBet, Case, Consent]:
        data[model._meta.model_name] = list(model.objects.filter(owner=request.user).values())
    data["notifications"] = list(
        Mail.objects.filter(owner=request.user, optional=True).values("created", "body", "sent")
    )
    return JsonResponse(data, headers={"Content-Disposition": "attachment; filename=account.json"})


def unsubscribe(request, proof):
    try:
        subject = signing.loads(proof, salt="unsubscribe")
    except signing.BadSignature:
        raise Http404 from None
    if request.method == "POST":
        Account.objects.filter(subject=subject).update(email_updates=False)
        Mail.objects.filter(owner__personal__subject=subject, optional=True, sent=None).update(send=False)
        return redirect("home")
    return page(request, "Stop optional email", forms.Form(), "Unsubscribe")


class Support(forms.Form):
    category = forms.ChoiceField(
        choices=[(s, s.title()) for s in ("question", "bug", "feedback", "privacy", "cancellation", "refund")]
    )
    body = forms.CharField(
        widget=forms.Textarea, max_length=2500, label="Message · Never share passwords or payment details"
    )


@login_required
def support(request):
    form = Support(request.POST if request.method == "POST" else None)
    if request.method == "POST" and "vote" in request.POST:
        if not request.POST["vote"].isascii() or not request.POST["vote"].isdecimal() or len(request.POST["vote"]) > 17:
            raise Http404
        proposal = get_object_or_404(Proposal, pk=request.POST["vote"], published=True)
        if proposal.voters.filter(pk=request.user.pk).exists():
            proposal.voters.remove(request.user)
        else:
            proposal.voters.add(request.user)
        return redirect("support")
    if form.is_valid():
        if limited("cases", request.profile.subject, 5):
            form.add_error(None, "Please try later.")
        else:
            Case.objects.create(owner=request.user, **form.cleaned_data)
            return redirect("support")
    return render(
        request,
        "support.html",
        {
            "form": form,
            "tickets": Case.objects.filter(owner=request.user).order_by("-created"),
            "proposals": Proposal.objects.filter(published=True),
            "votes": request.user.proposal_set.values_list("pk", flat=True),
            "notices": Bulletin.objects.order_by("-created")[:10],
        },
    )


@login_required
def welcome(request):
    p = request.profile
    if request.method == "POST":
        p.onboarding = min(3, p.onboarding + 1)
        p.save(update_fields=["onboarding"])
        return redirect("profile" if p.onboarding == 3 else "welcome")
    return render(request, "welcome.html", {"step": min(p.onboarding, 2)})
