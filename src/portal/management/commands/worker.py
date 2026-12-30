import logging
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from portal.jobs import tick


class Command(BaseCommand):
    help = "Run the persistent refresh scheduler"

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")
        parser.add_argument("--force", action="store_true", help="Ignore due times on the first tick")

    def handle(self, once, force, **options):
        while True:
            if not once:
                close_old_connections()
            try:
                tick(force)
            except Exception as exc:
                if once:
                    raise
                logging.getLogger("portal").error("Worker cycle failed (%s)", type(exc).__name__)
            if once:
                return
            force = False
            time.sleep(20)
