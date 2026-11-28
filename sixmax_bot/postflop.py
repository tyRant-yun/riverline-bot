"""Public-card value/check/fold reference. No range equity or EV claim."""

from .equity import DEFAULT_MODEL, estimate, payout, river_shared_nuts
from .preflop import Intent


def choose_postflop(ctx, model=None, deadline=None):
    obs = ctx.observation
    raises = [e for e in ctx.history if e.street == obs.street and e.kind == "raise"]
    call = obs.menu("call")
    if river_shared_nuts(obs.own_cards, obs.board):
        if obs.menu("check"):
            return Intent("check", "baseline_shared_nuts_check")
        if call:
            contributions = list(ctx.contributions)
            high = max(ctx.bets)
            for seat in range(6):
                if ctx.active[seat]:
                    contributions[seat] += min(high - ctx.bets[seat], ctx.stacks[seat])
            guaranteed = payout(contributions, ctx.active, {i: (1,) for i in range(6)}, ctx.actor) - call.amount
            if guaranteed >= 0:
                return Intent("call", "baseline_shared_nuts_call")
    if obs.menu("check"):
        opponents = [i for i in range(6) if i != ctx.actor and ctx.active[i] and ctx.stacks[i] > 0]
        if not opponents or raises:
            return Intent("check", "baseline_pot_control")
    result = estimate(ctx, model or DEFAULT_MODEL, deadline)
    details = (("callQChips", result.call_q), ("standardErrorChips", result.standard_error),
               ("equity", result.equity), ("samples", result.samples), ("assumption", result.model))
    if obs.menu("check"):
        # Value reference scales with the number of contenders; a fixed 55%
        # threshold in a five-way pot discards profitable value even under the
        # uniform/check-down assumptions. The margin represents realization risk.
        threshold = 1 / sum(ctx.active) + (model or DEFAULT_MODEL)["valueEquityMargin"]
        if result.equity >= threshold and obs.menu("raise"):
            return Intent("raise", "baseline_postflop_value",
                          ctx.bets[ctx.actor] + obs.pot // 2,
                          coverage="reference-model", details=details)
        return Intent("check", "baseline_postflop_check", coverage="reference-model", details=details)
    if call:
        margin = .15 * result.standard_error + (.05 * call.amount if obs.street < 3 else 0)
        if result.call_q > margin:
            return Intent("call", "baseline_postflop_price", coverage="reference-model", details=details)
    if obs.menu("fold"):
        return Intent("fold", "baseline_postflop_price_fold", coverage="reference-model", details=details)
    return Intent("safe", "unsupported_postflop_menu", coverage="unsupported")
