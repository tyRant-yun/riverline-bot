"""Six-player reference decisions, intentionally narrow outside RFI."""

from dataclasses import dataclass
import hashlib

from . import PROVIDER
from .cards import hand_class


@dataclass(frozen=True)
class Intent:
    kind: str
    reason: str
    raise_to_chips: int | None = None
    coverage: str = "reference"


def unsupported(family):
    return Intent("safe", "unsupported_preflop_" + family.lower(), coverage="unsupported")


def choose_preflop(ctx, table):
    obs = ctx.observation
    combo = hand_class(obs.own_cards)
    if ctx.family in ("RFI", "BB_OPTION"):
        token = "|".join((PROVIDER, table.digest, obs.seed, obs.player_id, obs.hand_id,
                          str(obs.sequence), ctx.position, ctx.family))
        slot = int.from_bytes(hashlib.sha256(token.encode()).digest()[:8], "big") / 2**64
        total = 0
        for action in table.nodes[ctx.position]["actions"]:
            total += action["frequenciesByClass"][combo]
            if slot < total:
                return Intent(action["kind"], "reference_rfi_v0", action.get("raiseToChips"))
    if ctx.raises and combo == "AA":
        if obs.menu("raise"):
            return Intent("raise", "reference_aa_continue_v0", obs.menu("raise").max)
        if obs.menu("call"):
            return Intent("call", "reference_aa_continue_v0")
    if ctx.family == "VS_OPEN" and 200 <= ctx.raises[0].amount <= 300:
        opener = ctx.raises[0].actor
        if ctx.stacks[opener] > 0:
            if combo == "KK":
                if obs.menu("raise"):
                    factor = 3 if ctx.actor > opener else 4
                    return Intent("raise", "reference_kk_3bet_v0", ctx.raises[0].amount * factor)
                if obs.menu("call") and obs.menu("call").amount <= 300:
                    return Intent("call", "reference_kk_call_v0")
            if ctx.actor == 1 and sum(ctx.active) == 2 and combo in ("QQ", "AKs", "AKo"):
                return Intent("call", "reference_bb_closing_call_v0")
    return unsupported(ctx.family)
