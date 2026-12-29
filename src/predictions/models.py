from django.db import models
from django.utils import timezone


class Backtest(models.Model):
    sport = models.CharField(max_length=3)
    created_at = models.DateTimeField(auto_now_add=True)
    configuration = models.JSONField()
    report = models.JSONField()


class Prediction(models.Model):
    """One immutable forecast per generation. A null backtest denotes a live run."""

    game = models.ForeignKey("games.Game", on_delete=models.PROTECT, related_name="predictions")
    backtest = models.ForeignKey(Backtest, null=True, on_delete=models.PROTECT, related_name="predictions")
    generated_at = models.DateTimeField(default=timezone.now)
    training_cutoff = models.DateTimeField()
    model = models.CharField(max_length=40)
    version = models.CharField(max_length=32)
    home_probability = models.FloatField()
    context = models.JSONField(default=dict)
    observed_home_win = models.BooleanField(null=True)

    @property
    def away_probability(self):
        return 1 - self.home_probability

    class Meta:
        indexes = [models.Index(fields=["game", "backtest", "-generated_at"])]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(home_probability__gte=0, home_probability__lte=1), name="valid_win_probability"
            ),
            models.UniqueConstraint(fields=["game", "backtest", "model"], name="single_forecast_in_run"),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Create another prediction to preserve history")
        super().save(*args, **kwargs)
