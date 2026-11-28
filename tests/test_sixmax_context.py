"""Actual PokerKit public prefixes independently exercise chip reconstruction."""

import pytest

from lab.sixmax.rules_probe import RuleOracle, fixed_deck, observation, passive_to_street
from sixmax_bot.context import POSITIONS, capture
from sixmax_bot.contracts import validate_request


@pytest.fixture(scope="module")
def oracle():
    rules = RuleOracle()
    yield rules
    rules.close()


def context(request):
    return capture(validate_request(request))


def test_all_physical_rotations_and_stable_player_identity(oracle):
    actions = []
    for position in (2, 3, 4, 5, 0, 1):
        # Preserve BB action via SB limp after all preceding folds.
        for dealer in range(6):
            ctx = context(oracle.request(actions, dealer=dealer, player_id="same-public-player"))
            assert ctx.actor == position
            assert ctx.position == POSITIONS[position]
            assert ctx.observation.player_id == "same-public-player"
        actions.append({"actor": position, "kind": "call" if position == 0 else "fold"})


def test_reraise_context_and_separate_multiway_depths(oracle):
    actions = [{"actor": 2, "kind": "raise", "amount": 250},
               {"actor": 3, "kind": "raise", "amount": 1000},
               {"actor": 4, "kind": "raise", "amount": 2200},
               {"actor": 5, "kind": "raise", "amount": 5000}]
    ctx = context(oracle.request(actions))
    assert ctx.family == "VS_RERAISE" and ctx.full_raises == 4 and not ctx.short_raise
    assert ctx.contributions == (50, 100, 250, 1000, 2200, 5000)
    assert ctx.effective_chips == (0, 10000, 10000, 10000, 10000, 10000)
    multi = context(oracle.request([actions[0], {"actor": 3, "kind": "call"}]))
    assert multi.family == "MULTIWAY" and multi.callers == 1
    limp = context(oracle.request([{"actor": 2, "kind": "call"}]))
    assert limp.family == "LIMPED"


def test_current_unequal_stacks_and_cross_street_public_accounting(oracle):
    deck = fixed_deck()
    actions = [{"actor": 2, "kind": "raise", "amount": 250}]
    for actor in (3, 4, 5, 0, 1):
        actions.append({"actor": actor, "kind": "call" if actor in (3, 1) else "fold"})
    ctx = context(oracle.request(actions, deck))
    assert ctx.observation.street == 1 and ctx.bets == (0,) * 6
    assert ctx.contributions == (50, 250, 250, 250, 0, 0)
    assert ctx.observation.pot == 800
    actions.append({"actor": 1, "kind": "raise", "amount": 500})
    ctx = context(oracle.request(actions, deck))
    assert ctx.effective_chips[1] == 9750
    assert ctx.contributions[1] == 750 and ctx.contributions[2] == 250


def test_short_allin_and_bet_collection_with_100bb_starts(oracle):
    deck = fixed_deck()
    actions, _ = passive_to_street(oracle, 1, deck)
    actions += [{"actor": 0, "kind": "raise", "amount": 9700},
                {"actor": 1, "kind": "raise", "amount": 9900},
                *[{"actor": a, "kind": "fold"} for a in (2, 3, 4, 5)]]
    request = oracle.request(actions, deck)
    assert not any(a["kind"] == "raise" for a in request["legal"])
    ctx = context(request)
    assert ctx.actor == 0 and ctx.stacks[0] == 200 and ctx.stacks[1] == 0

    # Equal 100BB starts: matched large contributions are collected before the turn.
    actions = [{"actor": 2, "kind": "raise", "amount": 250},
               *[{"actor": a, "kind": "fold"} for a in (3, 4, 5)],
               {"actor": 0, "kind": "call"}, {"actor": 1, "kind": "call"}]
    actions += [{"actor": 0, "kind": "raise", "amount": 9700},
                {"actor": 1, "kind": "call"}, {"actor": 2, "kind": "call"}]
    request = oracle.request(actions, deck)
    assert request["street"] == 2
    assert context(request).bets == (0,) * 6


def test_general_rule_oracle_sidepots_remain_separate_from_provider_start_domain(oracle):
    prefix = ["As", "Ah", "Ks", "Kh", "Qs", "Qh", "Js", "Jh", "8s", "8h", "6s", "6h",
              "2d", "2c", "3d", "7h", "2h", "9s", "2s", "Tc"]
    deck = prefix + [c for c in fixed_deck() if c not in prefix]
    state = oracle.replay([{"actor": 2, "kind": "raise", "amount": 3000},
                           *[{"actor": a, "kind": "call"} for a in (3, 4, 5, 0, 1)]],
                          deck=deck, stacks=[1000, 2000, 3000, 1000, 1000, 1000])
    assert state["complete"] and sum(state["stacks"]) == 9000
    assert sum(state["payoffs"]) == 0
    assert state["stacks"] == [6000, 2000, 1000, 0, 0, 0]  # sidepot + unmatched 1000 refund


def test_same_public_observation_does_not_include_hidden_or_future_cards(oracle):
    first = oracle.replay(deck=fixed_deck({2: ["As", "Ad"]}, seed=1))
    other = oracle.replay(deck=fixed_deck({2: ["As", "Ad"]}, seed=2))
    a, b = observation(first), observation(other)
    for field in ("requestId", "handId", "sessionId"):
        b[field] = a[field]
    assert a == b
