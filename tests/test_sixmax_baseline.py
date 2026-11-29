"""Baseline regressions use independent pot accounting and explicit public prefixes."""

from copy import deepcopy
from itertools import combinations

import pytest

from lab.sixmax.legacy import runtime as legacy_runtime
from lab.sixmax.rules_probe import RuleOracle, fixed_deck
from sixmax_bot.equity import payout, river_shared_nuts
from sixmax_bot.runtime import Runtime


def river(oracle, holes, board, bet=False):
    actions = [{"actor": a, "kind": "fold"} for a in (2, 3, 4, 5)]
    actions += [{"actor": 0, "kind": "call"}, {"actor": 1, "kind": "check"}]
    actions += [{"actor": a, "kind": "check"} for _ in range(2) for a in (0, 1)]
    if bet:
        actions.append({"actor": 0, "kind": "raise", "amount": 100})
    return oracle.request(actions, fixed_deck(holes, board))


@pytest.fixture(scope="module")
def oracle():
    rules = RuleOracle()
    yield rules
    rules.close()


def test_independent_sidepot_layers_dead_money_and_unmatched_return():
    contribution = [100, 200, 300, 0, 0, 0]
    scores = {0: (3,), 1: (2,), 2: (1,)}
    payouts = [payout(contribution, [True, True, True, False, False, False], scores, h)
               for h in range(3)]
    assert payouts == [300, 200, 100] and sum(payouts) == sum(contribution)
    folded = [payout(contribution, [False, True, True, False, False, False], scores, h)
              for h in range(3)]
    assert folded == [0, 500, 100]


def test_shared_board_detection_requires_global_nuts():
    assert river_shared_nuts(("2h", "2d"), ("Tc", "Jc", "Qc", "Kc", "Ac"))
    assert not river_shared_nuts(("As", "Kd"), ("2h", "3c", "4d", "5s", "6h"))
    assert not river_shared_nuts(("As", "Kd"), ("2h", "4h", "6h", "8h", "Th"))


def test_royal_board_call_fixes_old_exact_one_bb_loss(oracle):
    request = river(oracle, {1: ["4h", "4d"]}, ["Tc", "Jc", "Qc", "Kc", "Ac"], True)
    assert legacy_runtime().decide(request).action == {"kind": "fold"}
    result = Runtime().decide(request)
    assert result.action == {"kind": "call"} and result.fallback is None
    assert result.trace["reason"] == "baseline_shared_nuts_call"


def test_overpair_value_and_price_instead_of_absolute_category(oracle):
    runtime = Runtime()
    board = ["2c", "3d", "7h", "9s", "Jc"]
    value = runtime.decide(river(oracle, {0: ["Ac", "Ad"]}, board))
    assert value.action == {"kind": "raise", "amount": 100}
    call = runtime.decide(river(oracle, {1: ["Ac", "Kc"]}, board, True))
    assert call.action == {"kind": "call"} and call.trace["model"]["samples"] == 990
    assert call.trace["model"]["assumption"] == "uniform-hu-river-exact"


def test_common_limp_and_reraise_are_reference_not_uncovered_folds(oracle):
    runtime = Runtime()
    actions = [{"actor": 2, "kind": "call"}]
    request = oracle.request(actions, fixed_deck({3: ["As", "Ad"]}))
    result = runtime.decide(request)
    assert result.action == {"kind": "raise", "amount": 500} and result.fallback is None
    actions = [{"actor": 2, "kind": "raise", "amount": 250},
               {"actor": 3, "kind": "raise", "amount": 1000}]
    result = runtime.decide(oracle.request(actions, fixed_deck({4: ["Qs", "Qd"]})))
    assert result.fallback is None and result.trace["coverage"] == "reference-model"


def test_joint_model_is_deterministic_and_never_reuses_another_players_cards(oracle):
    runtime = Runtime()
    request = oracle.request([{"actor": 2, "kind": "raise", "amount": 800}],
                             fixed_deck({3: ["As", "Qs"]}))
    first = runtime.decide(request)
    runtime.decide(oracle.request(player_id="some-other-private-player"))
    second = runtime.decide(deepcopy(request))
    assert first.action == second.action and first.trace["model"] == second.trace["model"]
    assert first.elapsed_ms < 300 and first.fallback is None


def test_tie_payout_all_two_and_three_player_investments_conserve():
    for contribution in ([100, 100], [100, 200], [100, 200, 300], [50, 100, 200]):
        eligible = [True] * len(contribution)
        scores = {i: (1,) for i in range(len(contribution))}
        payouts = [payout(contribution, eligible, scores, i) for i in range(len(contribution))]
        assert sum(payouts) == pytest.approx(sum(contribution))
        for a, b in combinations(range(len(contribution)), 2):
            if contribution[a] == contribution[b]:
                assert payouts[a] == payouts[b]


def test_shared_royal_board_three_survivors_calls_correct_contestable_layers(oracle):
    actions = [{"actor": a, "kind": "fold"} for a in (2, 3, 4)]
    actions += [{"actor": 5, "kind": "call"}, {"actor": 0, "kind": "call"},
                {"actor": 1, "kind": "check"}]
    actions += [{"actor": a, "kind": "check"} for _ in range(2) for a in (0, 1, 5)]
    actions += [{"actor": 0, "kind": "raise", "amount": 100}]
    request = oracle.request(actions, fixed_deck({1: ["4h", "4d"]}, ["Tc", "Jc", "Qc", "Kc", "Ac"]))
    result = Runtime().decide(request)
    assert result.action == {"kind": "call"} and result.trace["reason"] == "baseline_shared_nuts_call"
