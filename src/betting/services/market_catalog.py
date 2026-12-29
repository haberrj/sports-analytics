from dataclasses import dataclass


@dataclass(frozen=True)
class MarketDefinition:
    market_id: int
    market_type: str
    handicap: float | None
    outcomes: dict[int, str]


class MarketCatalog:
    NFL_SPORT_ID = 14
    SPORT_IDS = {"MLB": 13, "NFL": NFL_SPORT_ID, "NHL": 15}

    SUPPORTED_MARKETS = {
        "Winner (incl. overtime)",
        "Handicap (incl. overtime)",
        "Total (incl. overtime)",
    }

    def __init__(self, definitions: dict[int, MarketDefinition]) -> None:
        self.definitions: dict[int, MarketDefinition] = definitions

    @classmethod
    def from_api(cls, payload: list[dict], *, sport_id: int = NFL_SPORT_ID, sport: str = "NFL") -> "MarketCatalog":
        definitions = {}

        for market in payload:
            if market["sportId"] != sport_id:
                continue

            allowed = {
                "NFL": cls.SUPPORTED_MARKETS,
                "MLB": {"Winner (incl. extra innings)", "Moneyline (incl. extra innings)"},
                "NHL": {
                    "Winner (incl. overtime and penalties)",
                    "Winner (incl. overtime and shootout)",
                    "Winner (incl. overtime)",
                    "Winner (incl. overtime & penalties)",
                },
            }[sport]
            if market["marketName"] not in allowed:
                continue
            if market["marketType"] == "moneyline":
                if market.get("period", "result") != "result" or market.get("playerProp"):
                    continue
                if len(market["outcomes"]) != 2 or {r["outcomeName"] for r in market["outcomes"]} != {"1", "2"}:
                    continue

            definition = MarketDefinition(
                market_id=market["marketId"],
                market_type=market["marketType"],
                handicap=market.get("handicap"),
                outcomes={outcome["outcomeId"]: outcome["outcomeName"] for outcome in market["outcomes"]},
            )
            definitions[definition.market_id] = definition
        return cls(definitions)

    def get(self, market_id: int) -> MarketDefinition | None:
        return self.definitions.get(market_id)
