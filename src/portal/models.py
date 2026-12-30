from django.db import models
from django.utils import timezone


class Job(models.Model):
    key = models.CharField(max_length=140, unique=True)
    due = models.DateTimeField(default=timezone.now)
    lease = models.DateTimeField(null=True)
    success = models.DateTimeField(null=True)
    failures = models.PositiveIntegerField(default=0)
    error = models.CharField(max_length=100, blank=True)
    details = models.JSONField(default=dict)
    state = models.JSONField(default=dict)


class Budget(models.Model):
    key = models.CharField(max_length=120, unique=True)
    used = models.PositiveIntegerField(default=0)
    after = models.DateTimeField(null=True)


class Report(models.Model):
    source = models.CharField(max_length=80)
    external_id = models.CharField(max_length=64)
    digest = models.CharField(max_length=64)
    league = models.CharField(max_length=3, db_index=True)
    team = models.ForeignKey("teams.Team", null=True, on_delete=models.PROTECT)
    player = models.CharField(max_length=120, blank=True)
    player_key = models.CharField(max_length=120, blank=True)
    topic = models.CharField(max_length=20)
    status = models.CharField(max_length=60, blank=True)
    title = models.CharField(max_length=320)
    url = models.URLField(max_length=1200)
    reliability = models.CharField(max_length=24)
    published = models.DateTimeField()
    retrieved = models.DateTimeField(default=timezone.now)
    superseded = models.DateTimeField(null=True)
    conflict = models.BooleanField(default=False)
    stats = models.JSONField(default=dict)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["source", "external_id", "digest"], name="report_version")]


class Analysis(models.Model):
    prediction = models.ForeignKey("predictions.Prediction", on_delete=models.CASCADE)
    key = models.CharField(max_length=64, unique=True)
    model = models.CharField(max_length=160)
    created = models.DateTimeField(default=timezone.now)
    evidence = models.JSONField()
    summary = models.TextField(blank=True)
    signals = models.JSONField(default=list)
    probability = models.FloatField(null=True)
    abstained = models.BooleanField(default=True)


class Incident(models.Model):
    key = models.CharField(max_length=180, unique=True)
    severity = models.CharField(max_length=20, default="warning")
    opened = models.DateTimeField(default=timezone.now)
    resolved = models.DateTimeField(null=True)
    alerted = models.DateTimeField(null=True)


class Quarantine(models.Model):
    league = models.CharField(max_length=3)
    reference = models.CharField(max_length=120)
    reason = models.CharField(max_length=100)
    observed = models.DateTimeField(auto_now_add=True)
    resolved = models.DateTimeField(null=True)


class Flag(models.Model):
    key = models.CharField(max_length=50, unique=True)
    enabled = models.BooleanField(default=False)
    percent = models.PositiveSmallIntegerField(default=100)


class DailyCount(models.Model):
    day = models.DateField(unique=True)
    views = models.PositiveBigIntegerField(default=0)
    errors = models.PositiveBigIntegerField(default=0)
    milliseconds = models.PositiveBigIntegerField(default=0)
