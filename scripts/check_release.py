"""Exercise the production Compose stack on a local Docker host, without a tunnel."""

import argparse
import base64
import json
import os
import secrets
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROBE = """
from urllib.request import Request, urlopen

from django.conf import settings
from django.contrib.auth import get_user_model

if settings.DEBUG or not settings.SESSION_COOKIE_SECURE or not settings.CSRF_COOKIE_SECURE:
    raise RuntimeError("Unexpected development settings")
from django.db import connections
for db in ("default","accounts"):
    conn=connections[db]
    tables=conn.introspection.table_names()
    assert ("auth_user" in tables)==(db=="accounts")
    assert ("games_game" in tables)==(db=="default")
    with conn.cursor() as c:
        c.execute("SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()")
        assert c.fetchone()[0]
        c.execute("SELECT rolsuper FROM pg_roles WHERE rolname=current_user")
        assert not c.fetchone()[0]
if not get_user_model().objects.filter(username="release-probe").exists():
    raise RuntimeError("Release test account missing")
for path, marker in (("/health/", b'"ok"'), ("/", b"NFL games"), ("/static/portal.css", b"--ink"),
                     ("/accounts/login/", b"csrfmiddlewaretoken")):
    headers = {"Host": "release.example.org", "X-Forwarded-Proto": "https"}
    with urlopen(Request("http://127.0.0.1:8000" + path, headers=headers), timeout=10) as response:
        secure = response.headers.get("Strict-Transport-Security")
        body = response.read()
        if path == "/" and b"Avoid gambling." not in body:
            raise RuntimeError("Risk notice missing")
        if response.status != 200 or marker not in body or not secure:
            raise RuntimeError(f"Bad response from {path}")
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-only", action="store_true", help="Validate the stack without starting containers")
    parser.add_argument("--image-id-file", type=Path, help="Record the staging image for CI inspection")
    options = parser.parse_args()
    project = "sports-check-" + secrets.token_hex(8)
    cli = ["docker", "compose"] if shutil.which("docker") else ["docker-compose"]
    env = {
        **os.environ,
        "COMPOSE_PROFILES": "",
        "WEB_IMAGE": f"sports-analytics:{project}",
        "DJANGO_SECRET_KEY": secrets.token_urlsafe(64),
        "POSTGRES_DB": "release_test",
        "ACCOUNT_DB_USER": "members",
        "ACCOUNT_DB_PASSWORD": secrets.token_urlsafe(32),
        "DB_ADMIN_PASSWORD": secrets.token_urlsafe(32),
        "ACCOUNT_ADMIN_PASSWORD": secrets.token_urlsafe(32),
        "DATA_KEYS": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
        "LEGAL_READY": "false",
        "ENVIRONMENT": "staging",
        "ALERT_WEBHOOK": "",
        "POSTGRES_USER": "release_test",
        "POSTGRES_PASSWORD": secrets.token_urlsafe(32),
        "ALLOWED_HOSTS": "release.example.org",
        "CLOUDFLARE_TUNNEL_TOKEN": "",
        "ODDSPAPI_TOKEN": "",
    }

    def compose(*args, capture=False):
        result = subprocess.run(
            [*cli, "--env-file", os.devnull, "-f", "docker-compose.yml", "-p", project, *args],
            cwd=ROOT,
            check=True,
            env=env,
            stdout=subprocess.PIPE if capture else None,
            text=True,
        )
        return result.stdout

    config = json.loads(compose("config", "--format", "json", capture=True))
    services = config["services"]
    db_volume = config["volumes"]["postgres_data"]
    if (
        config["name"] != project
        or set(services) != {"web", "db", "accounts", "certificates", "migrate", "worker"}
        or db_volume.get("external")
        or db_volume.get("name") != f"{project}_postgres_data"
        or any(
            service.get("ports") or service.get("network_mode") not in (None, "none") for service in services.values()
        )
        or any(mount.get("type") == "bind" for service in services.values() for mount in service.get("volumes", []))
        or services["web"]["environment"]["DJANGO_PRODUCTION"] != "true"
        or services["web"]["environment"]["DJANGO_DEBUG"] != "false"
    ):
        raise RuntimeError("Expected an isolated production stack with no host ports, bind mounts or tunnel")
    print("Release configuration passed", flush=True)
    if options.config_only:
        return

    manage = ("exec", "-T", "web", "python", "src/manage.py")
    try:
        compose("build", "web")
        if options.image_id_file:
            options.image_id_file.write_text(env["WEB_IMAGE"])
        compose("up", "-d", "--no-build", "--wait", "web")
        compose(*manage, "check", "--deploy")
        compose("run", "--rm", "--no-deps", "worker", "python", "src/manage.py", "worker", "--local-check")
        compose(
            *manage,
            "shell",
            "-c",
            "from django.contrib.auth import get_user_model; get_user_model().objects.create_user('release-probe')",
        )
        compose(*manage, "shell", "-c", PROBE)
        compose("restart", "web")
        compose("up", "-d", "--no-build", "--wait", "web")
        compose(*manage, "shell", "-c", PROBE)
        compose("up", "-d", "--no-build", "--force-recreate", "--wait", "db", "accounts", "web")
        compose(*manage, "shell", "-c", PROBE)
        print("Release checks passed after restart and recreation")
    finally:
        # Only the randomly named project and its own temporary volume.
        compose("down", "--volumes", "--remove-orphans")


if __name__ == "__main__":
    main()
