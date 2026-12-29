import json
from pathlib import Path

import requests
from django.core.management.base import BaseCommand, CommandError

from ingestion.schedules import LEAGUES, fetch_schedule, import_schedule


class Command(BaseCommand):
    help = "Refresh MLB or NHL regular-season results and fixtures by season start year."

    def add_arguments(self, parser):
        parser.add_argument("sport", choices=LEAGUES)
        parser.add_argument("year", type=int)
        parser.add_argument("--file", type=Path, help="Replay a saved schedule payload")

    def handle(self, sport, year, file, **options):
        try:
            payload = json.loads(file.read_text()) if file else fetch_schedule(sport, year)
            count = import_schedule(sport, year, payload)
        except (requests.RequestException, OSError, KeyError, ValueError, TypeError) as exc:
            raise CommandError(f"Could not import {sport} {year}: {exc}") from exc
        self.stdout.write(f"{sport} {year}: {count} distinct games")
