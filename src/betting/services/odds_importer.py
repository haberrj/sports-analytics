from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from betting.models import ExternalGameMapping, OddsSnapshot, SportsbookFixture, SportsbookRegion
from betting.services.fixture_matcher import START_TOLERANCE_MINUTES
from betting.services.market_catalog import MarketCatalog, MarketDefinition


@dataclass(frozen=True)
class OddsImportResult:
    fixtures_seen: int = 0
    fixtures_matched: int = 0
    fixtures_unmatched: int = 0
    snapshots_created: int = 0
    snapshots_existing: int = 0


class OddsImporter:
    MARKET_TYPES = {
        "moneyline": OddsSnapshot.MarketType.MONEYLINE,
        "spreads": OddsSnapshot.MarketType.SPREAD,
        "totals": OddsSnapshot.MarketType.TOTAL,
    }

    OUTCOME_SIDES = {
        "1": OddsSnapshot.Side.HOME,
        "2": OddsSnapshot.Side.AWAY,
        "over": OddsSnapshot.Side.OVER,
        "under": OddsSnapshot.Side.UNDER,
    }

    def __init__(
        self,
        *,
        market_catalog: MarketCatalog,
        sportsbook_region: SportsbookRegion,
        bookmaker: str,
        sport: str | None = None,
        tournament_id: int | None = None,
    ) -> None:
        self.tournament_id = tournament_id
        self.sport = sport
        self.market_catalog: MarketCatalog = market_catalog
        self.sportsbook_region: SportsbookRegion = sportsbook_region
        self.bookmaker: str = bookmaker

    @transaction.atomic
    def import_payload(self, payload: list[dict]) -> OddsImportResult:
        matched = 0
        unmatched = 0
        created = 0
        existing = 0
        seen = set()

        for fixture_payload in payload:
            fixture_id = fixture_payload["fixtureId"]
            mapping = (
                ExternalGameMapping.objects.filter(
                    provider=ExternalGameMapping.Provider.ODDSPAPI, external_fixture_id=fixture_id
                )
                .select_related("game")
                .first()
            )

            if mapping is None or (self.sport and mapping.game.season.league.abbreviation != self.sport):
                unmatched += 1
                continue

            matched += 1
            seen.add(mapping.game_id)
            bookmaker_payload = fixture_payload.get("bookmakerOdds", {}).get(self.bookmaker)

            # Existing mappings persist across postponements. Never renew a
            # price for the old kickoff until the provider agrees on the date.
            offered_start = parse_datetime(fixture_payload.get("startTime") or "")
            scheduled = mapping.game.start_time
            if (
                not bookmaker_payload
                or not bookmaker_payload.get("bookmakerIsActive", True)
                or bookmaker_payload.get("suspended", False)
                or (
                    self.sport
                    and (
                        scheduled is None
                        or not offered_start
                        or timezone.is_naive(offered_start)
                        or abs(offered_start - scheduled) > timedelta(minutes=START_TOLERANCE_MINUTES)
                    )
                )
            ):
                SportsbookFixture.objects.filter(game=mapping.game, sportsbook_region=self.sportsbook_region).update(
                    active_snapshots=[], checked_at=timezone.now()
                )
                continue

            sportsbook_fixture, _ = SportsbookFixture.objects.update_or_create(
                game=mapping.game,
                sportsbook_region=self.sportsbook_region,
                defaults={
                    "external_fixture_id": bookmaker_payload.get("bookmakerFixtureId"),
                    "event_url": bookmaker_payload.get("fixturePath"),
                    "scheduled_start": scheduled,
                    "tournament_id": self.tournament_id,
                },
            )

            active = []
            for market_id, market_payload in bookmaker_payload.get("markets", {}).items():
                if not market_payload.get("marketActive", True):
                    continue
                definition = self.market_catalog.get(int(market_id))
                if definition is None:
                    continue
                market_type = self.MARKET_TYPES.get(definition.market_type)
                if market_type is None:
                    continue
                market_created, market_existing, snapshot_ids = self._import_market(
                    sportsbook_fixture=sportsbook_fixture,
                    definition=definition,
                    market_payload=market_payload,
                    market_type=market_type,
                )

                active.extend(snapshot_ids)
                created += market_created
                existing += market_existing

            sportsbook_fixture.active_snapshots = active
            sportsbook_fixture.checked_at = timezone.now()
            sportsbook_fixture.save(update_fields=["active_snapshots", "checked_at"])

        # A successful full tournament response also retires withdrawn events.
        # Never clear other tournaments or bookmakers, or erase price history.
        if self.tournament_id is not None and self.sport:
            SportsbookFixture.objects.filter(
                sportsbook_region=self.sportsbook_region,
                tournament_id=self.tournament_id,
                game__season__league__abbreviation=self.sport,
                game__status="scheduled",
            ).exclude(game_id__in=seen).update(active_snapshots=[], checked_at=timezone.now())

        return OddsImportResult(
            fixtures_seen=len(payload),
            fixtures_matched=matched,
            fixtures_unmatched=unmatched,
            snapshots_created=created,
            snapshots_existing=existing,
        )

    def _import_market(
        self,
        *,
        sportsbook_fixture: SportsbookFixture,
        definition: MarketDefinition,
        market_payload: dict,
        market_type: str,
    ) -> tuple[int, int, list[int]]:
        active = []
        created = 0
        existing = 0

        for outcome_id, outcome_payload in market_payload.get("outcomes", {}).items():
            outcome_name = definition.outcomes.get(int(outcome_id))

            if outcome_name is None:
                continue

            side = self.OUTCOME_SIDES.get(outcome_name.lower())

            if side is None:
                continue

            player_payload = outcome_payload.get("players", {}).get("0")

            if not player_payload:
                continue

            if not player_payload.get("active", True):
                continue

            changed_at = parse_datetime(player_payload["changedAt"])

            if changed_at is None:
                raise ValueError(f"Invalid OddsPapi changedAt: {player_payload['changedAt']}")

            line = self._line_for_outcome(definition=definition, market_type=market_type, side=side)

            external_market_id = str(market_payload.get("bookmakerMarketId", definition.market_id))

            external_outcome_id = str(player_payload.get("bookmakerOutcomeId", outcome_id))

            snapshot, was_created = OddsSnapshot.objects.get_or_create(
                sportsbook_fixture=sportsbook_fixture,
                external_market_id=external_market_id,
                external_outcome_id=external_outcome_id,
                source_changed_at=changed_at,
                defaults={
                    "market_type": market_type,
                    "side": side,
                    "line": line,
                    "decimal_odds": Decimal(str(player_payload["price"])),
                    "american_odds": self._american_odds(player_payload.get("priceAmerican")),
                    "betslip_url": player_payload.get("betslip"),
                },
            )

            active.append(snapshot.pk)
            if was_created:
                created += 1
            else:
                existing += 1

        return created, existing, active

    @staticmethod
    def _line_for_outcome(*, definition: MarketDefinition, market_type: str, side: str) -> Decimal | None:
        if market_type == OddsSnapshot.MarketType.MONEYLINE or definition.handicap is None:
            return None

        line = Decimal(str(definition.handicap))

        if market_type == OddsSnapshot.MarketType.SPREAD and side == OddsSnapshot.Side.AWAY:
            return -line

        return line

    @staticmethod
    def _american_odds(value: str | int | None) -> int | None:
        if value is None:
            return None

        return int(value)
