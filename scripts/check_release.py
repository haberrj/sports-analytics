"""Exercise the production Compose stack on a local Docker host, without a tunnel."""

import argparse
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
if not get_user_model().objects.filter(username="release-probe").exists():
    raise RuntimeError("Release test account missing")
for path, marker in (("/health/", b'"ok"'), ("/", b"NFL games"), ("/static/portal.css", b"--ink"),
                     ("/accounts/login/", b"csrfmiddlewaretoken")):
    headers = {"Host": "release.example.org", "X-Forwarded-Proto": "https"}
    with urlopen(Request("http://127.0.0.1:8000" + path, headers=headers), timeout=10) as response:
        secure = response.headers.get("Strict-Transport-Security")
        if response.status != 200 or marker not in response.read() or not secure:
            raise RuntimeError(f"Bad response from {path}")
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-only", action="store_true", help="Validate the stack without starting containers")
    options = parser.parse_args()
    project = "sports-check-" + secrets.token_hex(8)
    cli = ["docker", "compose"] if shutil.which("docker") else ["docker-compose"]
    env = {
        **os.environ,
        "COMPOSE_PROFILES": "",
        "WEB_IMAGE": f"sports-analytics:{project}",
        "DJANGO_SECRET_KEY": secrets.token_urlsafe(64),
        "POSTGRES_DB": "release_test",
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
        or set(services) != {"web", "db"}
        or db_volume.get("external")
        or db_volume.get("name") != f"{project}_postgres_data"
        or any(service.get("ports") or service.get("network_mode") for service in services.values())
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
        compose("up", "-d", "--wait", "db")
        compose("run", "--rm", "--no-deps", "web", "python", "src/manage.py", "migrate", "--noinput")
        compose("up", "-d", "--no-build", "--wait", "web")
        compose(*manage, "check", "--deploy")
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
        compose("up", "-d", "--no-build", "--force-recreate", "--wait", "db", "web")
        compose(*manage, "shell", "-c", PROBE)
        print("Release checks passed after restart and recreation")
    finally:
        # Only the randomly named project and its own temporary volume.
        compose("down", "--volumes", "--remove-orphans")


if __name__ == "__main__":
    main()
