"""Strict public-observation boundary, without SDK or product dependencies."""

from dataclasses import dataclass
from uuid import UUID

RANKS = "23456789TJQKA"
DECK = frozenset(r + s for r in RANKS for s in "cdhs")
KINDS = frozenset(("fold", "check", "call", "raise"))
FIELDS = frozenset("""contract requestId handId sessionId revision sequence playerId
originPlayers actor dealerSeat street ownCards board stacks startingStacks bets active
pot smallBlind bigBlind handIndex history legal seed budgetMs""".split())


def integer(value, low=0, high=1_000_000):
    return type(value) is int and low <= value <= high


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


@dataclass(frozen=True)
class Event:
    actor: int
    kind: str
    street: int
    amount: int | None = None


@dataclass(frozen=True)
class Legal:
    kind: str
    amount: int | None = None
    min: int | None = None
    max: int | None = None


@dataclass(frozen=True)
class SixmaxObservation:
    request_id: str
    hand_id: str
    session_id: str
    revision: int
    sequence: int
    player_id: str
    actor: int
    dealer_seat: int
    street: int
    own_cards: tuple[str, ...]
    board: tuple[str, ...]
    stacks: tuple[int, ...]
    starting_stacks: tuple[int, ...]
    bets: tuple[int, ...]
    active: tuple[bool, ...]
    pot: int
    hand_index: int
    history: tuple[Event, ...]
    legal: tuple[Legal, ...]
    seed: str
    budget_ms: int

    def menu(self, kind):
        return next((a for a in self.legal if a.kind == kind), None)


def validate_request(raw):
    require(type(raw) is dict and raw.keys() == FIELDS, "strict_request_fields")
    require(raw["contract"] == "riverline-bot/2", "unsupported_contract")
    for name in ("requestId", "handId", "sessionId"):
        value = raw[name]
        require(type(value) is str and len(value) == 36, "invalid_identity")
        require(str(UUID(value)) == value, "invalid_identity")
    for name, limit in (("playerId", 100), ("seed", 128)):
        require(type(raw[name]) is str and 1 <= len(raw[name]) <= limit, "invalid_identity")
    for name in ("revision", "sequence", "actor", "dealerSeat", "street", "pot",
                 "handIndex", "budgetMs", "smallBlind", "bigBlind", "originPlayers"):
        require(integer(raw[name]), "invalid_integer")
    require(raw["originPlayers"] == 6, "only_sixmax_supported")
    require(raw["smallBlind"] == 50 and raw["bigBlind"] == 100, "unsupported_blinds")
    require(raw["actor"] < 6 and raw["dealerSeat"] < 6 and raw["street"] < 4,
            "invalid_seat_or_street")
    require(raw["handIndex"] >= 1 and 1 <= raw["budgetMs"] <= 1000, "invalid_budget")
    for name in ("ownCards", "board"):
        require(type(raw[name]) is list and all(type(c) is str and c in DECK for c in raw[name]),
                "invalid_cards")
    cards = raw["ownCards"] + raw["board"]
    require(len(raw["ownCards"]) == 2 and len(raw["board"]) == (0, 3, 4, 5)[raw["street"]]
            and len(set(cards)) == len(cards), "invalid_cards")
    for name in ("stacks", "startingStacks", "bets"):
        require(type(raw[name]) is list and len(raw[name]) == 6
                and all(integer(v) for v in raw[name]), "invalid_amount_array")
    require(raw["startingStacks"] == [10000] * 6, "only_100bb_starts_supported")
    require(type(raw["active"]) is list and len(raw["active"]) == 6
            and all(type(v) is bool for v in raw["active"]), "invalid_active")
    require(sum(raw["stacks"]) + raw["pot"] == 60000, "ledger_total_conflict")
    require(all(b <= 10000 - s for b, s in zip(raw["bets"], raw["stacks"])),
            "ledger_bets_conflict")
    actor = raw["actor"]
    require(raw["active"][actor] and raw["stacks"][actor] > 0
            and sum(raw["active"]) >= 2, "inactive_actor")
    history = raw["history"]
    require(type(history) is list and len(history) <= 300
            and raw["sequence"] == len(history), "invalid_sequence")
    events = []
    for event in history:
        require(type(event) is dict and {"actor", "kind", "street"} <= event.keys()
                and event.keys() <= {"actor", "kind", "street", "amount"}, "invalid_history")
        require(integer(event["actor"], 0, 5) and integer(event["street"], 0, raw["street"])
                and type(event["kind"]) is str and event["kind"] in KINDS, "invalid_history")
        require("amount" not in event or integer(event["amount"]), "invalid_history_amount")
        require(event["kind"] != "raise" or "amount" in event, "missing_raise_to")
        events.append(Event(**event))
    require(type(raw["legal"]) is list and 1 <= len(raw["legal"]) <= 4, "invalid_legal")
    menu = []
    price = min(max(raw["bets"]) - raw["bets"][actor], raw["stacks"][actor])
    for action in raw["legal"]:
        require(type(action) is dict and "kind" in action
                and action.keys() <= {"kind", "amount", "min", "max"}, "invalid_legal")
        kind = action["kind"]
        require(type(kind) is str and kind in KINDS, "invalid_legal")
        require(all(integer(v) for k, v in action.items() if k != "kind"), "invalid_legal_amount")
        if kind == "raise":
            require(action.keys() == {"kind", "min", "max"}
                    and max(raw["bets"]) < action["min"] <= action["max"]
                    <= raw["stacks"][actor] + raw["bets"][actor], "invalid_raise_bounds")
        else:
            require(action.keys() <= {"kind", "amount"}, "invalid_legal_bounds")
            if kind == "call":
                require(price > 0 and action.get("amount") == price, "invalid_call_price")
            elif kind == "check":
                require(price == 0 and action.get("amount", 0) == 0, "invalid_check_price")
            else:
                require("amount" not in action, "invalid_fold_amount")
        menu.append(Legal(**action))
    require(len({a.kind for a in menu}) == len(menu), "duplicate_legal_action")
    return SixmaxObservation(
        raw["requestId"], raw["handId"], raw["sessionId"], raw["revision"],
        raw["sequence"], raw["playerId"], actor, raw["dealerSeat"], raw["street"],
        tuple(raw["ownCards"]), tuple(raw["board"]), tuple(raw["stacks"]),
        tuple(raw["startingStacks"]), tuple(raw["bets"]), tuple(raw["active"]), raw["pot"],
        raw["handIndex"], tuple(events), tuple(menu), raw["seed"], raw["budgetMs"],
    )
