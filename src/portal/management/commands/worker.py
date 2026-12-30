import logging
import time
from concurrent.futures import ThreadPoolExecutor

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import close_old_connections

from portal.jobs import tick


def refresh(lane, force):
    while True:
        close_old_connections()
        try:
            tick(force, lane)
        except Exception as exc:
            logging.getLogger("portal").error("Worker cycle failed (%s)", type(exc).__name__)
        finally:
            close_old_connections()
        force = False
        time.sleep(20)


class Command(BaseCommand):
    help = "Run the persistent refresh scheduler"

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")
        parser.add_argument("--local-check", action="store_true", help="Update the heartbeat without polling providers")
        parser.add_argument("--force", action="store_true", help="Ignore due times on the first tick")

    def handle(self, once, force, local_check, **options):
        if local_check:
            tick(force, "health")
            return
        if once:
            tick(force)
            return
        # A long schedule bootstrap must not delay verification mail or incident detection.
        lanes = [*settings.LEAGUES, "reports", "mail", "health"]
        with ThreadPoolExecutor(max_workers=len(lanes)) as workers:
            futures = [workers.submit(refresh, lane, force) for lane in lanes]
            for future in futures:
                future.result()
