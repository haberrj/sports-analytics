import uuid
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone

from vault.fields import PrivateText

USER = settings.AUTH_USER_MODEL


class Account(models.Model):
    owner = models.OneToOneField(USER, on_delete=models.CASCADE, related_name="personal")
    subject = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    display_name = PrivateText(blank=True)
    avatar = models.CharField(max_length=16, blank=True)
    email = PrivateText(blank=True)
    verified = models.BooleanField(default=False)
    mfa_secret = PrivateText(blank=True)
    last_code = models.BigIntegerField(default=0)
    epoch = models.PositiveIntegerField(default=0)
    theme = models.CharField(max_length=8, default="system")
    language = models.CharField(max_length=2, default="en")
    region = models.CharField(max_length=2, blank=True)
    acknowledged = models.CharField(max_length=24, blank=True)
    acknowledged_at = models.DateTimeField(null=True)
    hide_odds = models.BooleanField(default=False)
    hide_links = models.BooleanField(default=True)
    leagues = models.JSONField(default=list)
    teams = models.JSONField(default=list)
    email_updates = models.BooleanField(default=False)
    inbox_updates = models.BooleanField(default=False)
    onboarding = models.PositiveSmallIntegerField(default=0)
    customer = PrivateText(blank=True)
    subscription = PrivateText(blank=True)
    tier = models.CharField(max_length=30, default="free")
    state = models.CharField(max_length=30, blank=True)
    paid_until = models.DateTimeField(null=True)
    billing_time = models.BigIntegerField(default=0)
    cancel_pending = models.BooleanField(default=False)
    referral = models.UUIDField(null=True)
    checkout = PrivateText(blank=True)

    @property
    def paid(self):
        return bool(self.state in {"active", "trialing"} and self.paid_until and self.paid_until > timezone.now())

    @property
    def label(self):
        return self.display_name or self.owner.get_username()

    @property
    def initials(self):
        return "".join(w[0] for w in self.label.split()[:2]).upper() or "?"


class Consent(models.Model):
    visitor = models.UUIDField(db_index=True)
    owner = models.ForeignKey(USER, null=True, on_delete=models.CASCADE)
    version = models.CharField(max_length=16)
    analytics = models.BooleanField()
    advertising = models.BooleanField()
    created = models.DateTimeField(auto_now_add=True)


class Receipt(models.Model):
    event = models.CharField(max_length=180, unique=True)
    created = models.DateTimeField(auto_now_add=True)
    kind = models.CharField(max_length=100)
    amount = models.BigIntegerField(default=0)
    currency = models.CharField(max_length=10, blank=True)


class Audit(models.Model):
    actor = models.UUIDField(null=True)
    action = models.CharField(max_length=100)
    created = models.DateTimeField(auto_now_add=True)


class Throttle(models.Model):
    key = models.CharField(max_length=96, unique=True)
    until = models.DateTimeField()
    count = models.PositiveIntegerField(default=0)


class Mail(models.Model):
    owner = models.ForeignKey(USER, on_delete=models.CASCADE)
    kind = models.CharField(max_length=28)
    body = PrivateText()
    dedup = models.CharField(max_length=160, unique=True, default=uuid.uuid4)
    optional = models.BooleanField(default=False)
    inbox = models.BooleanField(default=False)
    send = models.BooleanField(default=False)
    sent = models.DateTimeField(null=True)
    created = models.DateTimeField(auto_now_add=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    retry = models.DateTimeField(default=timezone.now)


class Case(models.Model):
    owner = models.ForeignKey(USER, on_delete=models.CASCADE)
    category = models.CharField(max_length=20)
    body = PrivateText()
    reply = PrivateText(blank=True)
    resolved = models.BooleanField(default=False)
    created = models.DateTimeField(auto_now_add=True)


class Proposal(models.Model):
    title = models.CharField(max_length=140)
    published = models.BooleanField(default=False)
    voters = models.ManyToManyField(USER, blank=True)


class Bulletin(models.Model):
    kind = models.CharField(max_length=30, choices=[("news", "Announcement"), ("release", "Changelog")])
    body = models.TextField()
    created = models.DateTimeField(auto_now_add=True)


class Preferences(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    odds_format = models.CharField(
        max_length=10, choices=[("decimal", "Decimal"), ("american", "American")], default="decimal"
    )
    sportsbook_id = models.BigIntegerField(null=True, blank=True)

    @property
    def sportsbook(self):
        from betting.models import Sportsbook

        return Sportsbook.objects.filter(pk=self.sportsbook_id).first() if self.sportsbook_id else None


class TrackedBet(models.Model):
    class Mode(models.TextChoices):
        MOCK = "mock", "Mock"
        REAL = "real", "Real"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    snapshot_id = models.BigIntegerField()

    @property
    def snapshot(self):
        if "snapshot" in self.__dict__:
            return self.__dict__["snapshot"]
        from betting.models import OddsSnapshot

        return OddsSnapshot.objects.select_related("sportsbook_fixture__game").filter(pk=self.snapshot_id).first()

    @snapshot.setter
    def snapshot(self, value):
        self.snapshot_id = value.pk
        self.__dict__["snapshot"] = value

    stake = models.DecimalField(max_digits=10, decimal_places=2)
    price = models.DecimalField(max_digits=8, decimal_places=4)
    mode = models.CharField(max_length=4, choices=Mode.choices)
    recorded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-recorded_at", "-pk"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(stake__gt=0, price__gt=1, mode__in=["mock", "real"]), name="valid_bet_terms"
            )
        ]

    @property
    def result(self):
        from games.models import Game

        if self.snapshot is None:
            return "pending"
        game = self.snapshot.sportsbook_fixture.game
        if game.status == Game.Status.CANCELLED:
            return "void"
        if game.status != Game.Status.FINAL or None in (game.home_score, game.away_score):
            return "pending"
        if game.home_score == game.away_score:
            return "void"
        home_won = game.home_score > game.away_score
        return "won" if home_won == (self.snapshot.side == "home") else "lost"

    @property
    def payout(self):
        if self.result == "pending":
            return None
        if self.result == "void":
            return self.stake
        if self.result == "lost":
            return Decimal("0.00")
        return (self.stake * self.price).quantize(Decimal(".01"), rounding=ROUND_HALF_UP)

    @property
    def profit(self):
        return None if self.payout is None else self.payout - self.stake
