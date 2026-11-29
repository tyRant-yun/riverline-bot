"""Stateless decision path: strict observation -> public context -> legal reference."""

from dataclasses import dataclass
from time import perf_counter

from . import PROVIDER, __version__
from .context import capture
from .contracts import validate_request
from .postflop import choose_postflop
from .preflop import choose_preflop
from .reference import Reference


def safe_action(obs):
    for kind in ("check", "fold", "call", "raise"):
        if action := obs.menu(kind):
            return {"kind": kind, **({"amount": action.min} if kind == "raise" else {})}
    raise ValueError("empty_legal_menu")


def legalize(obs, intent):
    if intent.kind == "safe":
        return safe_action(obs), intent.reason
    menu = obs.menu(intent.kind)
    if not menu:
        return safe_action(obs), "intent_not_legal"
    if intent.kind != "raise":
        return {"kind": intent.kind}, None
    target = intent.raise_to_chips
    if type(target) is not int or target < menu.min:
        return safe_action(obs), "size_below_min"
    return {"kind": "raise", "amount": min(target, menu.max)}, (
        "size_capped" if target > menu.max else None)


@dataclass(frozen=True)
class Decision:
    action: dict
    fallback: str | None
    elapsed_ms: float
    trace: dict


class Runtime:
    def __init__(self, reference=None, clock=perf_counter):
        self.reference = reference if reference is not None else Reference()
        self.clock = clock

    def decide(self, raw):
        started = self.clock()
        obs = validate_request(raw)
        deadline = started + max(0, obs.budget_ms - 10) / 1000
        # Invalid public histories are rejected, not disguised as a strategy fallback.
        ctx = capture(obs)
        fallback = None
        intent = None
        if self.clock() >= deadline:
            action, fallback = safe_action(obs), "local_deadline"
        else:
            try:
                intent = (choose_postflop(ctx, self.reference.model, deadline) if obs.street
                          else choose_preflop(ctx, self.reference, deadline))
                action, fallback = legalize(obs, intent)
            except Exception:
                action, fallback = safe_action(obs), "policy_error"
            if self.clock() >= deadline:
                action, fallback = safe_action(obs), "local_deadline"
        elapsed = max(0, (self.clock() - started) * 1000)
        trace = {"provider": PROVIDER, "version": __version__, "dataHash": self.reference.digest,
                 "nodeKey": f"{obs.street}:{ctx.position}:{ctx.family}",
                 "coverage": intent.coverage if intent else "fallback",
                 "reason": intent.reason if intent else fallback,
                 "requestedRaiseTo": intent.raise_to_chips if intent else None,
                 "effectiveChips": ctx.effective_chips, "contributions": ctx.contributions}
        if intent and intent.details:
            trace["model"] = dict(intent.details)
        return Decision(action, fallback, elapsed, trace)

    def reply(self, raw):
        result = self.decide(raw)
        return {"requestId": raw["requestId"], "handId": raw["handId"],
                "revision": raw["revision"], "sequence": raw["sequence"], "source": PROVIDER,
                "action": result.action, "elapsedMs": result.elapsed_ms, "fallback": result.fallback}
