"""Public-card value/check/fold reference. No range equity or EV claim."""

from .cards import personal_strong
from .preflop import Intent


def choose_postflop(ctx):
    obs = ctx.observation
    raises = [e for e in ctx.history if e.street == obs.street and e.kind == "raise"]
    if len(raises) > 1:
        return Intent("safe", "unsupported_postflop_reraise", coverage="unsupported")
    strong = personal_strong(obs.own_cards, obs.board)
    if obs.menu("check"):
        opponents = [i for i in range(6) if i != ctx.actor and ctx.active[i] and ctx.stacks[i] > 0]
        if strong and not raises and opponents and obs.menu("raise"):
            return Intent("raise", "reference_postflop_value_v0",
                          ctx.bets[ctx.actor] + obs.pot // 2)
        return Intent("check", "reference_postflop_check_v0")
    call = obs.menu("call")
    if strong and len(raises) == 1 and call and call.amount * 4 <= obs.pot:
        return Intent("call", "reference_postflop_small_call_v0")
    if obs.menu("fold"):
        return Intent("fold", "reference_postflop_fold_v0")
    return Intent("safe", "unsupported_postflop_menu", coverage="unsupported")
