"""Platform contracts exercise the real database and HTTP boundary with synthetic provider responses."""

import hashlib
import hmac
import json
import time
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

import pyotp
import pytest
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.management import call_command
from django.db import connection
from django.test import Client
from django.utils import timezone

from betting.models import OddsSnapshot
from games.models import Game
from integration.test_workflows import slate, snapshot
from portal import billing, context, jobs, sports
from portal.guard import enabled
from portal.markets import moneylines
from portal.models import Analysis, Budget, DailyCount, Flag, Incident, Job, Quarantine, Report
from predictions.models import Prediction
from vault.models import Account, Audit, Case, Consent, Mail, Proposal, Receipt, TrackedBet
from vault.services import account, deliver, enqueue

pytestmark = pytest.mark.django_db

PASSWORD = "Test-willow456!river"
ACK = {"adult": "on", "understand": "on", "region": "CA"}


def member(client, name="fan", **kwargs):
    user = get_user_model().objects.create_user(name, password=PASSWORD, **kwargs)
    client.force_login(user)
    return account(user)


def forecast(game):
    return Prediction.objects.create(
        game=game, home_probability=0.55, model="forest", version="v1", training_cutoff=timezone.now(), context={}
    )


def test_accounts_mail_recovery_authenticator_and_revocation(client, settings):
    settings.DATA_KEYS = [Fernet.generate_key()]
    data = {
        "username": "fan",
        "email": "private@example.org",
        "terms": "on",
        "password1": PASSWORD,
        "password2": PASSWORD,
    }
    assert client.post("/join/", data).status_code == 302
    p = Account.objects.get()
    assert p.email == data["email"] and not p.owner.email and p.owner.check_password(PASSWORD)
    with connection.cursor() as c:
        c.execute("SELECT email FROM vault_account")
        assert "private" not in c.fetchone()[0]
    settings.DATA_KEYS = [Fernet.generate_key(), *settings.DATA_KEYS]
    call_command("private_data", "rotate")
    settings.DATA_KEYS = settings.DATA_KEYS[:1]
    credentials = {"username": "fan", "password": PASSWORD}
    assert client.post("/accounts/login/", credentials).status_code == 200
    verify = urlsplit(Mail.objects.get().body.splitlines()[1]).path
    assert client.get(verify).status_code == 200
    assert client.post(verify).status_code == 302
    assert client.post(verify).status_code == 400
    assert client.post("/accounts/login/", credentials).status_code == 302
    other = Client()
    other.force_login(p.owner)
    security = "/accounts/security/"
    assert client.post(security, {"password": PASSWORD, "action": "revoke"}).status_code == 302
    assert other.get("/accounts/profile/").status_code == 302
    client.post("/recover/", {"username": "fan"})
    reset = urlsplit(Mail.objects.get(kind="reset").body.splitlines()[1]).path
    assert client.post(reset, {"new_password1": PASSWORD, "new_password2": PASSWORD}).status_code == 302
    assert client.post(reset).status_code == 400
    assert client.post("/accounts/login/", credentials).status_code == 302
    seed = client.get(security).context["setup"]
    assert seed not in str(client.session.items())
    code = pyotp.TOTP(seed).now()
    assert client.post(security, {"password": PASSWORD, "action": "enable", "code": code}).status_code == 302
    assert client.post("/accounts/login/", dict(credentials, code=code)).status_code == 200
    Account.objects.update(last_code=0)
    assert client.post("/accounts/login/", dict(credentials, code=pyotp.TOTP(seed).now())).status_code == 302
    assert client.post(security, {"password": PASSWORD, "action": "delete", "confirm": "DELETE"}).status_code == 200
    call_command("private_data", "expire")


def test_support_export_notification_privacy_and_deletion(client):
    team = slate("NFL")[0].home_team
    p = member(client)
    p.email = "fan@example.org"
    p.verified = True
    p.save()
    assert client.get("/welcome/").status_code == 200
    for _ in range(3):
        response = client.post("/welcome/")
    assert response.url == "/accounts/profile/"
    endpoint = "/accounts/profile/"
    values = {
        "theme": "dark",
        "avatar": "ice",
        "language": "de",
        "leagues": ["NFL"],
        "teams": [team.pk],
        "display_name": "Ice Fan",
        "email_updates": True,
        "inbox_updates": True,
    }
    assert client.post(endpoint, values).status_code == 302
    p.refresh_from_db()
    assert p.initials == "IF" and p.teams == [team.pk]
    assert b"Verzichte" in client.get("/following/").content
    assert b'aria-label="Profile' in client.get(endpoint).content
    assert client.post("/support/", {"category": "bug", "body": "Private message"}).status_code == 302
    proposal = Proposal.objects.create(title="Proposal", published=True)
    assert client.post("/support/", {"vote": proposal.pk}).status_code == 302
    assert b"Private message" in client.get("/support/").content
    other = Client()
    member(other, "other")
    assert b"Private message" not in other.get("/support/").content
    msg = enqueue(p, "News", "Hello", True, "msg1")
    assert enqueue(p, "News", "Hello", True, "msg1").pk == msg.pk
    with patch("vault.services.send_mail", side_effect=OSError):
        assert deliver() == 0
    msg.refresh_from_db()
    assert msg.attempts == 1 and msg.retry > timezone.now()
    Mail.objects.filter(pk=msg.pk).update(retry=timezone.now())
    assert deliver() == 1
    body = mail.outbox[-1].body
    assert "Never chase" in body
    assert client.post(urlsplit(body.split("Unsubscribe: ")[1]).path).status_code == 302
    p.refresh_from_db()
    assert not p.email_updates
    export = client.post("/accounts/export/").json()
    assert export["case"][0]["body"] == "Private message"
    assert export["votes"] == ["Proposal"]
    assert "mfa_secret" not in export["account"]
    assert (
        client.post("/accounts/security/", {"action": "delete", "password": PASSWORD, "confirm": "DELETE"}).status_code
        == 302
    )
    assert not Case.objects.exists() and not Mail.objects.exists()
    assert not Audit.objects.filter(actor=p.subject).exists()


def test_consent_appearance_ad_and_safety(client, settings):
    settings.LEGAL_READY = True
    settings.FEATURES = {"ads": True}
    settings.AD_CONFIG = {"text": "Local sponsor", "approved": True}
    assert b"Local sponsor" not in client.get("/").content
    assert client.post("/theme/", {"theme": "dark", "next": "//bad.example"}).url == "/"
    assert b'data-theme="dark"' in client.get("/").content
    assert client.post("/theme/", {"theme": "other"}).status_code == 400
    assert client.post("/safety/", {"region": "CA"}).status_code == 200
    assert client.post("/safety/", ACK).status_code == 302
    client.post("/cookies/", {"choice": "none"})
    assert b"Local sponsor" not in client.get("/").content
    client.post("/cookies/", {"choice": "custom", "advertising": "on"})
    assert b"Local sponsor" in client.get("/").content
    assert not DailyCount.objects.exists()
    client.post("/cookies/", {"choice": "all"})
    client.get("/")
    assert DailyCount.objects.get().views == 1
    client.post("/safety/", {"withdraw": "1"})
    assert b"Local sponsor" not in client.get("/").content
    flag = Flag.objects.create(key="ads", enabled=True, percent=0)
    assert not enabled("ads")
    flag.percent = 100
    flag.save()
    assert enabled("ads")
    p = member(client)
    client.post("/theme/", {"theme": "light"})
    client.post("/cookies/", {"choice": "none"})
    assert Consent.objects.get(owner=p.owner).advertising is False
    assert b'data-theme="light"' in client.get("/").content
    assert Client(enforce_csrf_checks=True).post("/theme/", {"theme": "light"}).status_code == 403


def test_research_boundaries_and_odds(client):
    game = slate("NFL")[-1]
    pred = forecast(game)
    q = snapshot(game)
    OddsSnapshot.objects.create(
        sportsbook_fixture=q.sportsbook_fixture,
        market_type="moneyline",
        side="away",
        decimal_odds=2,
        source_changed_at=q.source_changed_at,
        external_market_id="market",
        external_outcome_id="away",
    )
    away, home = moneylines(game, pred)
    assert [home["gap"], home["expected"], away["gap"], away["expected"]] == pytest.approx([5, 10, -5, -10])
    path = f"/games/NFL/{game.pk}/"
    assert b"Record bet" not in client.get(path).content
    member(client)
    client.post("/safety/", ACK)
    body = client.get(path).content
    assert body.count(b"Record bet") == 2 and b"External sportsbook" not in body
    assert b"+5 percentage points" in body and b"Estimated return" in body
    assert client.post(f"/bets/record/{q.pk}/", {"stake": "12", "mode": "real"}).status_code == 200
    assert not TrackedBet.objects.exists()
    for path in (
        "/teams/NFL/?simulate=1",
        "/teams/NFL/West/?against=East&season=2023",
        "/news/NFL/?topic=news&team=West",
        "/performance/NFL/?model=forest&season=2023",
        "/status/",
        "/faq/",
        "/plans/",
        "/legal/",
        "/safety/",
        "/cookies/",
        "/teams/MLB/",
    ):
        response = client.get(path)
        assert response.status_code == 200 and b"Avoid gambling." in response.content
    assert client.get("/teams/NFL/West/?against=East").context["count"] == 6
    assert client.get("/api/v1/games/NFL/").json()["games"][0]["home_probability"] == 0.55
    assert client.get("/api/v1/status/").json()["version"] == 1
    assert client.get("/operations/").status_code == 302
    staff = Client()
    admin = member(staff, "staff", is_staff=True)
    assert staff.get("/api/v1/admin/metrics/").status_code == 403
    admin.owner.is_superuser = True
    admin.owner.save()
    assert staff.get("/operations/").status_code == 200
    assert staff.get("/api/v1/admin/metrics/").json()["accounts"] == 2
    assert Audit.objects.filter(action="aggregate-api").exists()
    game.start_time = timezone.now() - timedelta(days=1)
    game.status = "final"
    game.home_score = 0
    game.away_score = 3
    game.save()
    assert not sports.closing(game, pred)
    OddsSnapshot.objects.update(
        fetched_at=game.start_time - timedelta(minutes=1), source_changed_at=game.start_time - timedelta(minutes=2)
    )
    assert len(sports.closing(game, pred)) == 2
    assert all(o["expected"] is None for o in moneylines(game, pred))


def test_seeded_playoff_rules():
    for league, n, expected in [("NFL", 4, 7), ("MLB", 3, 6), ("NHL", 2, 8)]:
        ordered = list(range(1, 17))
        groups = {i: {t for t in ordered if t % n == i} for i in range(n)}
        matched = sports.field(league, ordered, groups)
        assert len({t for pair in matched for t in pair if t}) == expected
        assert sports.field(league, ordered, {}) == []
    assert sports.rank("NHL", [4, 1, 0, 3, 7])[0] == 11


def test_scheduler_quota_lease_and_recovery(settings, monkeypatch):
    settings.LEAGUES = ["NHL", "NFL"]
    settings.BOOKS = [{"key": "sample", "slug": "sample", "country": "CA"}]
    monkeypatch.delenv("ODDSPAPI_TOKEN", raising=False)
    game = slate("NFL")[-1]
    with patch.object(
        jobs,
        "load_season",
        side_effect=lambda league, year: {} if league == "NFL" else (_ for _ in ()).throw(TimeoutError("secret")),
    ):
        call_command("worker", once=True)
        jobs.tick()
    assert Job.objects.get(key="schedule:NHL").error == "TimeoutError"
    assert Job.objects.get(key="odds:NFL:sample:CA").error == "missing odds credentials"
    assert Job.objects.get(key="forecast:NFL").details["created"] == 1
    assert Incident.objects.count() >= 2
    job = Job.objects.get(key="forecast:NFL")
    assert jobs.forecast(job, "NFL")["status"] == "unchanged"
    job.lease = timezone.now() + timedelta(minutes=1)
    job.save()
    assert not jobs.run(job.key, 1, Mock(), force=True)
    settings.PRODUCTION_MODELS = {"NFL": "invalid"}
    with pytest.raises(jobs.Paused):
        jobs.forecast(job, "NFL")
    Game.objects.filter(pk=game.pk).update(status="postponed")
    assert jobs.odds(job, "NFL", {})["status"].startswith("offseason")
    jobs.reserve("test", 1)
    with pytest.raises(jobs.Paused):
        jobs.reserve("test", 1)
    assert Budget.objects.get().used == 1
    client = Mock()
    client._get.return_value = [{"tournamentName": "NFL", "tournamentId": 42}]
    assert jobs.tournament(client, "NFL") == jobs.tournament(client, "NFL") == 42
    client._get.assert_called_once()
    client._get.return_value = []
    with pytest.raises(jobs.Paused):
        jobs.tournament(client, "NHL")
    settings.TOURNAMENTS = {"NHL": 12}
    assert jobs.tournament(client, "NHL") == 12


def test_quarantine_and_repair():
    with (
        patch.object(jobs, "fetch_schedule", return_value={}),
        patch.object(jobs, "import_schedule", return_value=None),
    ):
        with pytest.raises(jobs.Paused):
            jobs.load_season("MLB", 2023)
        assert Quarantine.objects.filter(resolved=None).count() == 1
        g = slate("MLB")[0]
        assert jobs.load_season("MLB", 2023)["unknown_times"] == 0
        assert not Quarantine.objects.filter(resolved=None).exists()
        Game.objects.filter(pk=g.pk).update(home_score=80)
        with pytest.raises(jobs.Paused):
            jobs.validate("MLB")


def test_feeds_revisions_and_grounded_context(client, settings, monkeypatch):
    now = timezone.now()
    g = slate("NFL")[-1]
    pred = forecast(g)
    p = member(client)
    p.teams = [g.home_team_id]
    p.inbox_updates = True
    p.save()
    source = {
        "id": "official",
        "url": "https://example.org",
        "league": "NFL",
        "authorized": True,
        "topic": "injury",
        "players": {"3": "33"},
        "daily_limit": 5,
    }
    item = {
        "id": "1",
        "url": "https://example.org/a",
        "title": "Update",
        "published": now.isoformat(),
        "status": "out",
        "team": "West",
        "player": "West Player",
        "player_id": 3,
    }
    with patch.object(context, "fetch", return_value=json.dumps({"items": [item]}).encode()):
        assert context.ingest(None, source) == {"updated": 1}
        assert context.ingest(None, source) == {"updated": 0}
    assert context.store_report(source, dict(item, title="Updated"), now)
    assert Report.objects.filter(superseded=None).count() == 1
    report = Report.objects.get(superseded=None)
    assert b"Updated" in client.get("/news/NFL/?team=West").content
    assert client.get(f"/players/NFL/feed/{report.pk}/").status_code == 200
    context.notify(None)
    context.notify(None)
    assert Mail.objects.get().inbox
    with pytest.raises(jobs.Paused):
        context.ingest(None, dict(source, authorized=False))
    with pytest.raises(jobs.Paused):
        context.fetch("http://example.org/")
    settings.FEATURES = {"context": True, "experiment": True}
    settings.LLM_CONFIG = {
        "url": "https://example.org",
        "model": "test",
        "approved": True,
        "token_env": "TEST_LLM",
        "daily_units": 5,
        "units_per_request": 1,
    }
    monkeypatch.setenv("TEST_LLM", "dummy")
    result = {"signals": [{"id": report.pk, "kind": "injury"}], "abstain": False, "probability": 0.52}
    raw = {"choices": [{"message": {"content": json.dumps(result)}}]}
    with patch.object(context, "fetch", return_value=json.dumps(raw).encode()) as provider:
        assert context.analyze(None) == {"generated": 1}
        assert not context.explain(pred)
        provider.assert_called_once()
    assert Analysis.objects.get().probability == 0.52
    pred.refresh_from_db()
    assert pred.home_probability == 0.55
    context.store_report(source, dict(item, title="More"), now)
    with patch.object(context, "complete", return_value=result):
        assert context.explain(pred).abstained
    context.store_report(dict(source, id="secondary"), dict(item, status="active"), now)
    assert context.explain(pred).abstained
    assert Report.objects.filter(conflict=True).count() == 2
    Game.objects.filter(pk=g.pk).update(status="final", home_score=0, away_score=1)
    assert context.experimental_scores("NFL")["test"]["baseline"]["games"] == 1


def test_hosted_billing_signed_delivery_and_cancellation(client, settings, monkeypatch):
    p = member(client)
    p.verified = True
    p.email = "test@example.org"
    p.save()
    assert client.post("/billing/checkout/", {"tier": "plus"}).status_code == 404
    client.post("/safety/", ACK)
    settings.PLANS = {"plus": {"label": "Plus", "price": "approved", "approved": True, "promotions": True}}
    settings.FEATURES = {"billing": True}
    settings.LEGAL_READY = True
    monkeypatch.setenv("STRIPE_SECRET_KEY", "dummy")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "dummy")
    monkeypatch.setenv("PAYMENT_APPROVED", "true")
    session = SimpleNamespace(id="checkout", url="https://checkout.stripe.com/example")
    with (
        patch.object(billing.stripe.Customer, "create", return_value=SimpleNamespace(id="cust")),
        patch.object(billing.stripe.checkout.Session, "create", return_value=session) as create,
    ):
        assert client.post("/billing/checkout/", {"tier": "plus"}).url == session.url
        assert create.call_args.kwargs["allow_promotion_codes"]
    with patch.object(billing.stripe.billing_portal.Session, "create", return_value=session):
        assert client.post("/billing/portal/").status_code == 302
    now = int(time.time())
    data = {
        "id": "sub",
        "object": "subscription",
        "metadata": {"subject": str(p.subject)},
        "customer": "cust",
        "status": "active",
        "items": {"data": [{"price": {"id": "approved"}, "current_period_end": now + 3000}]},
    }
    event = {
        "object": "event",
        "type": "customer.subscription.created",
        "created": now,
        "livemode": False,
        "id": "event",
        "data": {"object": data},
    }
    payload = json.dumps(event)

    def send(signature):
        return client.post(
            "/billing/hook/", data=payload, content_type="application/json", HTTP_STRIPE_SIGNATURE=signature
        )

    assert send("invalid").status_code == 400
    digest = hmac.new(b"dummy", f"{now}.{payload}".encode(), hashlib.sha256).hexdigest()
    for _ in range(2):
        assert send(f"t={now},v1={digest}").status_code == 204
    p.refresh_from_db()
    assert p.paid and p.tier == "plus" and Receipt.objects.count() == 1
    billing.apply_event(dict(event, id="other", type="customer.subscription.deleted", created=now + 5))
    billing.apply_event(dict(event, id="late"))
    p.refresh_from_db()
    assert not p.paid and p.state == "canceled"


def test_api_contracts(client):
    from pathlib import Path

    from players.models import NFLPlayer, NFLPlayerGameStats
    from portal import operations

    spec = json.loads(Path(operations.__file__).with_name("openapi.json").read_text())

    def validate(schema, value):
        if value is None:
            assert schema.get("nullable")
            return
        if schema["type"] == "object":
            props = schema.get("properties")
            if props:
                assert set(value) == set(schema["required"])
                for key, child in props.items():
                    validate(child, value[key])
            else:
                for v in value.values():
                    validate(schema["additionalProperties"], v)
        elif schema["type"] == "array":
            for item in value:
                validate(schema["items"], item)
        else:
            assert (
                type(value)
                in {"integer": (int,), "boolean": (bool,), "number": (float, int), "string": (str,)}[schema["type"]]
            )
            assert value in schema.get("enum", [value])

    first = slate("NFL")[0]
    athlete = NFLPlayer.objects.create(external_id="p", first_name="Sample", last_name="Player", position="QB")
    NFLPlayerGameStats.objects.create(game=first, player=athlete, team=first.home_team, passing_yards=204)
    assert b"204" in client.get(f"/players/NFL/nfl/{athlete.pk}/").content
    member(client, "staff", is_staff=True, is_superuser=True)
    for path, methods in spec["paths"].items():
        name = methods["get"]["responses"]["200"]["content"]["application/json"]["schema"]["$ref"].split("/")[-1]
        response = client.get(path.replace("{sport}", "NFL"))
        validate(spec["components"]["schemas"][name], response.json())
        assert response["Cache-Control"] == "private, no-store"
    assert client.get("/api/v1/games/XYZ/").status_code == 404


@pytest.mark.parametrize("league,size,n", [("MLB", 15, 3), ("NFL", 16, 4), ("NHL", 16, 2)])
def test_tournament_simulations(league, size, n):
    from random import Random

    fields = []
    records = {i: [i, 3, 0, 0, 0] for i in range(1, 2 * size + 1)}
    for offset in [0, size]:
        teams = list(range(1 + offset, size + 1 + offset))
        fields.append(sports.field(league, teams, {i: {t for t in teams if t % n == i} for i in range(n)}))
    winner = sports.playoff_winner(league, fields, records, Random(22))
    assert winner in [t for pairs in fields for pair in pairs for t in pair]
    assert winner == sports.playoff_winner(league, fields, records, Random(22))


def test_lane_isolation_staleness_and_delivery(client, settings, monkeypatch):
    settings.LEAGUES = ["MLB"]
    settings.FEEDS = [
        {
            "id": "local",
            "league": "MLB",
            "authorized": True,
            "daily_limit": 5,
            "fresh_minutes": 10,
            "url": "https://example.org",
        }
    ]
    with patch.object(jobs, "load_season") as schedule, patch.object(context, "fetch", return_value=b'{"items":[]}'):
        jobs.tick(lane="reports")
        assert Job.objects.get(key="feed:local").details["stale"]
        call_command("worker", local_check=True)
        assert Incident.objects.filter(key="job feed:local", resolved=None).exists()
        assert client.get("/api/v1/status/").json()["scheduler"]
        schedule.assert_not_called()
    monkeypatch.setenv("ALERT_WEBHOOK", "https://example.org/alerts")
    with patch.object(context, "fetch") as requests:
        jobs.tick(True, "health")
        jobs.tick(True, "health")
        requests.assert_called_once()
    config = {
        "token_env": "SMOKE_CONTEXT",
        "url": "https://example.org",
        "format": "structured",
        "model": "check",
        "units_per_request": 1,
        "daily_units": 1,
    }
    monkeypatch.setenv("SMOKE_CONTEXT", "sample")
    with patch.object(context, "fetch", return_value=b'{"abstain":true}'):
        assert context.complete(config, {"sources": []})["abstain"]
        with pytest.raises(jobs.Paused):
            context.complete(config, {})
    with patch("portal.context.socket.getaddrinfo", return_value=[(0, 0, 0, 0, ("127.0.0.1", 443))]):
        with pytest.raises(jobs.Paused, match="non-public"):
            context.fetch("https://example.org")
    rss = (
        b"<rss><channel><item><title>Results</title><link>https://example.org/r</link>"
        b"<pubDate>Wed, 30 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>"
    )
    assert next(context.articles({"format": "rss"}, rss))["title"] == "Results"
    assert next(
        context.articles({"format": "x"}, b'{"data":[{"text":"R","id":"1","created_at":"2026-01-01T10:00:00Z"}]}')
    )["url"].endswith("/1")


def test_region_limits_and_consent_expiry(client):
    game = slate("NFL")[-1]
    q = snapshot(game)
    p = member(client)
    path = f"/games/NFL/{game.pk}/"
    client.post("/safety/", dict(ACK, region="DE"))
    assert not client.get(path).context["offers"]
    target = f"/bets/record/{q.pk}/"
    assert client.post(target, {"stake": 10, "mode": "mock"}).status_code == 302
    assert not TrackedBet.objects.exists()
    client.post("/safety/", ACK)
    assert client.get(path).context["offers"]
    Account.objects.filter(pk=p.pk).update(acknowledged_at=timezone.now() - timedelta(days=181))
    assert not client.get(path).context["offers"]
    assert client.get(target).url == "/safety/"


def test_standings_and_reproducibility(client):
    from teams.models import Conference, Division, Team, TeamSeason

    records = slate("NHL")
    Game.objects.update(phase="regular_season")
    season = records[0].season
    teams = list(Team.objects.all())
    for i in range(2, 32):
        key = "T" + str(i)
        teams.append(Team.objects.create(external_id=key, city="North", name=key, slug=key, abbreviation=key))
    for j in range(2):
        c = Conference.objects.create(league=season.league, name=str(j), abbreviation=str(j))
        for d in range(2):
            div = Division.objects.create(conference=c, name=str(d), abbreviation=str(d))
            offset = j * 16 + d * 8
            for team in teams[offset : offset + 8]:
                TeamSeason.objects.update_or_create(
                    team=team,
                    season=season,
                    defaults={
                        "name": team.name,
                        "city": team.city,
                        "abbreviation": team.abbreviation,
                        "conference": c,
                        "division": div,
                    },
                )
    path = "/teams/NHL/?simulate=1&seed=65"
    result = client.get(path).context
    assert result["draws"] == 200 and result["remaining"] == 1 and len(result["brackets"]) == 2
    assert sum(row[4] for row in result["table"]) == pytest.approx(1)
    assert sum(row[3] for row in result["table"]) == pytest.approx(16)
    assert result["table"] == client.get(path).context["table"]
