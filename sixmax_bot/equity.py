"""Small six-player check-down reference, not a solved or observed opponent model.

All cards come from own private cards plus the public prefix. Unknown hands,
including folded hands, share one deck. Owing players use an explicit shared
looseness variable, never an asserted product of independent fold frequencies.
"""

from dataclasses import dataclass
import hashlib
from itertools import combinations
import json
import math
import random
from time import perf_counter

from .cards import evaluate
from .contracts import DECK

DEFAULT_MODEL = {"samples": 192, "sharedLooseness": [.5, 1.5],
                 "cheapContinue": .8, "expensiveContinue": .12, "valueEquityMargin": .15}


@dataclass(frozen=True)
class Estimate:
    equity: float
    call_q: float
    standard_error: float
    samples: int
    model: str


def payout(contributions, eligible, scores, hero):
    """Each height includes dead money, but only eligible contributors can win it."""
    result = 0.0
    previous = 0
    for height in sorted({c for c in contributions if c > 0}):
        contributors = [i for i, c in enumerate(contributions) if c >= height]
        layer = (height - previous) * len(contributors)
        contenders = [i for i in contributors if eligible[i]]
        if hero in contenders:
            best = max(scores[i] for i in contenders)
            winners = [i for i in contenders if scores[i] == best]
            if hero in winners:
                result += layer / len(winners)
        previous = height
    return result


def river_shared_nuts(hole, board):
    if len(board) != 5:
        return False
    board_rank = evaluate(board)
    if evaluate(tuple(hole) + tuple(board)) != board_rank:
        return False
    visible = set(hole) | set(board)
    # Board-only is not sufficient: four-to-a-flush/ordinary straights can be beaten.
    return all(evaluate(pair + tuple(board)) <= board_rank
               for pair in combinations(sorted(DECK - visible), 2))


def estimate(ctx, model, deadline=None):
    obs = ctx.observation
    hero = ctx.actor
    opponents = [i for i in range(6) if i != hero and ctx.active[i]]
    call = obs.menu("call")
    price = call.amount if call else 0
    own_score = evaluate(tuple(obs.own_cards) + tuple(obs.board)) if obs.street == 3 else None
    deck = sorted(DECK - set(obs.own_cards) - set(obs.board))
    if obs.street == 3 and len(opponents) == 1:
        other = opponents[0]
        contributions = list(ctx.contributions)
        contributions[hero] += price
        # The highest bettor already paid; short all-in calls cannot win its excess layer.
        q, equity = [], 0.0
        for index, pair in enumerate(combinations(deck, 2)):
            if deadline and index % 32 == 0 and perf_counter() >= deadline:
                raise TimeoutError("equity_deadline")
            other_score = evaluate(pair + tuple(obs.board))
            scores = {hero: own_score, other: other_score}
            q.append(payout(contributions, ctx.active, scores, hero) - price)
            equity += 1 if own_score > other_score else .5 if own_score == other_score else 0
        return Estimate(equity / len(q), sum(q) / len(q), 0, len(q), "uniform-hu-river-exact")
    token = json.dumps([obs.seed, obs.hand_id, obs.player_id, obs.sequence,
                        sorted(obs.own_cards), obs.board], separators=(",", ":"))
    rng = random.Random(int.from_bytes(hashlib.sha256(token.encode()).digest()[:8], "big"))
    count = model["samples"]
    totals, equity = [], 0.0
    unknown = [i for i in range(6) if i != hero]
    board_needed = 5 - len(obs.board)
    high = max(ctx.bets)
    for index in range(count):
        if deadline and index % 8 == 0 and perf_counter() >= deadline:
            raise TimeoutError("equity_deadline")
        drawn = rng.sample(deck, 10 + board_needed)
        board = tuple(obs.board) + tuple(drawn[10:])
        holes = {seat: tuple(drawn[n * 2:n * 2 + 2]) for n, seat in enumerate(unknown)}
        scores = {hero: evaluate(tuple(obs.own_cards) + board)}
        scores.update({seat: evaluate(holes[seat] + board) for seat in opponents})
        eligible = list(ctx.active)
        contributions = list(ctx.contributions)
        contributions[hero] += price
        looseness = rng.choice(model["sharedLooseness"])
        for seat in opponents:
            owing = min(high - ctx.bets[seat], ctx.stacks[seat])
            if owing > 0:
                fraction = owing / max(1, obs.pot + price + owing)
                base = model["cheapContinue"] if fraction <= .15 else model["expensiveContinue"]
                probability = max(.05, min(.95, base * looseness))
                if rng.random() <= probability:
                    contributions[seat] += owing
                else:
                    eligible[seat] = False
        contenders = [seat for seat in range(6) if eligible[seat]]
        best = max(scores[seat] for seat in contenders)
        winners = [seat for seat in contenders if scores[seat] == best]
        equity += (1 / len(winners)) if hero in winners else 0
        totals.append(payout(contributions, eligible, scores, hero) - price)
    average = sum(totals) / count
    variance = max(0, sum((x - average) ** 2 for x in totals) / (count - 1))
    return Estimate(equity / count, average, math.sqrt(variance / count), count,
                    "joint-uniform-correlated-continuation-v1")
