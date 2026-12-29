import json
from datetime import UTC, datetime

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from predictions.pipeline.engine import compare, generate


class Command(BaseCommand):
    help = "Compare V1 models over a historical interval or append live pregame forecasts."

    def add_arguments(self, parser):
        parser.add_argument("mode", choices=["backtest", "live"])
        parser.add_argument("sport", choices=settings.PRODUCTION_MODELS)
        parser.add_argument("--start", help="First test cutoff (UTC date, inclusive)")
        parser.add_argument("--end", help="Data cutoff (UTC date, exclusive for periods)")
        parser.add_argument("--days", type=int, default=7)

    def handle(self, mode, sport, start, end, days, **kwargs):
        try:
            if mode == "live":
                if start or end:
                    raise ValueError("Live forecasts use the current time")
                created, skipped = generate(sport, days)
                result = {"created": len(created), "skipped": skipped}
            else:
                if not start or not end:
                    raise ValueError("Backtests require --start and --end")
                run = compare(
                    sport,
                    datetime.strptime(start, "%Y-%m-%d").replace(tzinfo=UTC),
                    datetime.strptime(end, "%Y-%m-%d").replace(tzinfo=UTC),
                )
                result = {
                    "run": run.pk,
                    "periods": len(run.report["periods"]),
                    "overall": run.report["overall"],
                    "selected": run.report["selected"],
                }
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(json.dumps(result, indent=2))
