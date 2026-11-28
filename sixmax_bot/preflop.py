"""Six-player reference decisions, intentionally narrow outside RFI."""

from dataclasses import dataclass
import hashlib

from . import PROVIDER
from .cards import hand_class
from .equity import DEFAULT_MODEL, estimate


@dataclass(frozen=True)
class Intent:
    kind: str
    reason: str
    raise_to_chips: int | None = None
    coverage: str = "reference"
    details: tuple = ()


def unsupported(family):
    return Intent("safe", "unsupported_preflop_" + family.lower(), coverage="unsupported")


def choose_preflop(ctx, table, deadline=None):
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
    if ctx.raises and combo in ("AA", "KK") and len(ctx.raises) > 1:
        if obs.menu("raise"):
            return Intent("raise", "baseline_premium_reraise", obs.menu("raise").max)
        if obs.menu("call"):
            return Intent("call", "baseline_premium_call")
    if ctx.family == "VS_OPEN" and 200 <= ctx.raises[0].amount <= 400:
        opener = ctx.raises[0].actor
        if ctx.stacks[opener] > 0:
            if combo in ("AA", "KK", "QQ", "AKs", "AKo"):
                if obs.menu("raise"):
                    factor = 3 if ctx.actor > opener else 4
                    return Intent("raise", "baseline_value_3bet", ctx.raises[0].amount * factor)
                if obs.menu("call") and obs.menu("call").amount <= 300:
                    return Intent("call", "baseline_premium_call")
            if ctx.actor == 1 and sum(ctx.active) == 2 and combo in ("QQ", "AKs", "AKo"):
                return Intent("call", "baseline_bb_closing_call")
    if not ctx.raises and ctx.family == "LIMPED" and combo in ("AA", "KK", "QQ", "AKs", "AKo"):
        limpers = sum(e.kind == "call" and e.street == 0 for e in ctx.history)
        return Intent("raise", "baseline_value_iso", 400 + 100 * limpers)
    call = obs.menu("call")
    if not call:
        return Intent("check", "baseline_free_option") if obs.menu("check") else unsupported(ctx.family)
    result = estimate(ctx, getattr(table, "model", DEFAULT_MODEL), deadline)
    margin = .15 * result.standard_error + .05 * call.amount
    # Small cold calls retain a position/realization filter; large prices use the
    # declared check-down model, never a silent nearest-neighbor HU range.
    if call.amount <= 300:
        pair = len(combo) == 2
        suited = combo.endswith("s")
        high, low = ("23456789TJQKA".index(c) + 2 for c in combo[:2])
        playable = (pair or high == 14 or low >= 10 or
                    (suited and high >= 8 and high - low <= 3))
        if ctx.position not in ("BB", "SB") and not suited and not pair and low < 11:
            playable = False
        if not playable:
            return Intent("fold", "baseline_preflop_realization_fold", coverage="reference-model")
    details = (("callQChips", result.call_q), ("standardErrorChips", result.standard_error),
               ("equity", result.equity), ("samples", result.samples), ("assumption", result.model))
    return Intent("call" if result.call_q > margin else "fold", "baseline_preflop_price",
                  coverage="reference-model", details=details)
