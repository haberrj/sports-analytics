"""Exercise an isolated database and loopback server. Never import deployment credentials."""

import os
import secrets
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.request import urlopen
from wsgiref.simple_server import WSGIRequestHandler, make_server

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
AXE = Path(os.getenv("AXE_PATH", "node_modules/axe-core/axe.min.js")).resolve()


class Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


def app(tmp, password):
    sys.path.insert(0, str(ROOT / "src"))
    for name in ("ACCOUNT_DB_HOST", "DATA_KEYS", "APPROVED_REGIONS", "FEATURES", "ENABLED_LEAGUES", "LEGAL_READY"):
        os.environ.pop(name, None)
    os.environ.update(
        DJANGO_SETTINGS_MODULE="config.settings",
        DJANGO_SECRET_KEY=secrets.token_urlsafe(64),
        DJANGO_PRODUCTION="false",
        DJANGO_DEBUG="false",
        ALLOWED_HOSTS="127.0.0.1",
    )
    from django.conf import settings
    from django.core.wsgi import get_wsgi_application

    settings.DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": str(Path(tmp) / "fixtures.db")}}
    settings.STATIC_ROOT = Path(tmp) / "static"
    settings.MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")
    import django

    django.setup()
    from django.contrib.auth import get_user_model
    from django.core.management import call_command
    from django.utils import timezone

    from integration.test_workflows import slate, snapshot
    from predictions.models import Prediction

    call_command("migrate", interactive=False, verbosity=0)
    call_command("collectstatic", interactive=False, verbosity=0)
    g = slate("NFL")[-1]
    get_user_model().objects.create_user("reader", password=password)
    Prediction.objects.create(
        game=g, home_probability=0.55, model="forest", version="v1", training_cutoff=timezone.now()
    )
    snapshot(g, minutes=8, price="1.85")
    snapshot(g, minutes=2)
    return get_wsgi_application()


def visit(browser, base, width, mode, password):
    page = browser.new_page(viewport={"width": width, "height": 810}, color_scheme="light")
    page.set_default_timeout(12000)
    page.add_init_script(path=AXE)
    failures = []
    page.on("pageerror", lambda exception: failures.append(str(exception)))

    def check(label):
        page.wait_for_load_state("load")
        assert page.locator("main h1").count() == 1, label
        assert page.get_by_role("complementary", name="Gambling risks").is_visible()
        assert "Never chase" in page.locator(".risk").inner_text()
        assert "heading" in page.get_by_role("main").aria_snapshot()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), label
        if directory := os.getenv("SCREENSHOTS"):
            page.screenshot(path=f"{directory}/{label}-{width}.png", full_page=True)
        violations = page.evaluate("""async () => (await axe.run(document, {runOnly: {
            type: 'tag', values: ['wcag2a','wcag2aa','wcag21a','wcag21aa']}})).violations
            .map(v=>[v.id,v.nodes.slice(0,3).map(n=>n.target)])""")
        if violations:
            failures.append([label, violations])
        print(width, label, violations, flush=True)

    page.goto(base)
    page.keyboard.press("Tab")
    assert page.locator(".skip").evaluate("a=>a===document.activeElement")
    page.keyboard.press("Enter")
    assert page.evaluate("getComputedStyle(document.documentElement).colorScheme") == "light"
    page.emulate_media(color_scheme="dark")
    assert page.evaluate("getComputedStyle(document.documentElement).colorScheme") == "dark"
    page.locator(".appearance summary").focus()
    page.keyboard.press("Enter")
    page.locator(".appearance button").first.wait_for()
    page.locator(f'.appearance button[value="{mode}"]').press("Enter")
    page.wait_for_selector(f'html[data-theme="{mode}"]')
    page.reload()
    assert page.locator("html").get_attribute("data-theme") == mode
    check("games")
    page.locator(".match").first.click()
    assert not page.locator(".offer").count()
    page.goto(base + "/accounts/login/")
    check("login")
    page.fill("#id_username", "reader")
    page.fill("#id_password", password)
    page.locator("main button").click()
    page.wait_for_selector(".identity")
    page.locator(".appearance summary").focus()
    page.keyboard.press("Enter")
    page.locator(".appearance button").first.wait_for()
    page.locator(f'.appearance button[value="{mode}"]').press("Enter")
    page.wait_for_selector(f'html[data-theme="{mode}"]')
    page.goto(base + "/safety/")
    check("safety")
    page.select_option("#id_region", "CA")
    page.check("#id_adult")
    page.check("#id_understand")
    page.locator("main .primary").click()
    page.locator(".match").first.click()
    page.locator(".offer summary").first.press("Enter")
    check("comparison")
    page.get_by_text("Record bet", exact=True).first.click()
    check("tracking")
    page.fill("#id_stake", "12.50")
    page.locator("main button").click()
    assert page.locator("main article").count()
    check("ledger")
    for path in ["accounts/profile", "performance/NFL", "teams/NFL/West", "cookies", "faq", "news/NFL"]:
        page.goto(base + "/" + path + "/")
        check(path.replace("/", "-"))
    page.close()
    assert not failures, failures


def load_probe(base):
    def get(index):
        start = time.monotonic()
        with urlopen(base + ["/", "/api/v1/status/", "/api/v1/games/NFL/"][index % 3], timeout=10) as r:
            assert r.status == 200 and r.read()
        return time.monotonic() - start

    with ThreadPoolExecutor(max_workers=4) as pool:
        timings = sorted(pool.map(get, range(40)))
    print("Local smoke, 40 requests, four clients, p95", round(timings[37], 3), "s")
    assert timings[37] < 5


def main():
    password = secrets.token_urlsafe(24)
    with TemporaryDirectory() as tmp, make_server("127.0.0.1", 0, app(tmp, password), handler_class=Quiet) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            load_probe(base)
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM") or None)
                for width, mode in [(360, "dark"), (1280, "light")]:
                    visit(browser, base, width, mode, password)
                browser.close()
        finally:
            server.shutdown()


if __name__ == "__main__":
    main()
