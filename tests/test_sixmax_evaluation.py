"""Independent analytical checks for audit math and the public-policy bridge."""

from copy import deepcopy

import pytest

from lab.sixmax.match_audit import paired_summary
from lab.sixmax.public_baselines import PublicPolicy, verify_sources
from lab.sixmax.rules_probe import RuleOracle
from lab.sixmax.solver_audit import deviations, model


def test_board_royal_tie_has_exact_call_value_and_known_exploitability():
    report = {"input": {"board": ["Tc", "Jc", "Qc", "Kc", "Ac"], "pot": 200,
                        "ranges": [{"2h2d": 1}, {"4h4d": 1}]},
              "privateCards": [["2h2d"], ["4h4d"]]}
    weights, equity, show, called = model(report)
    assert weights == [[1]] and equity == [[.5]]
    assert show == [[100]] and called == [[100]]
    # IP wins half of 400 after calling 100; current-node net return is 100.
    assert report["input"]["pot"] - called[0][0] == 100
    assert deviations(weights, show, called, 200, [0], [0])["exploitabilityBb"] == .5
    assert deviations(weights, show, called, 200, [0], [1])["exploitabilityBb"] == 0


def test_card_removal_is_joint_and_not_independent_range_multiplication():
    report = {"input": {"board": ["2c", "3d", "7h", "9s", "Jc"], "pot": 200,
                        "ranges": [{"AcAd": 1, "5c4c": 1}, {"AcKc": 1, "KhKd": 1}]},
              "privateCards": [["AcAd", "5c4c"], ["AcKc", "KhKd"]]}
    weights, _, _, _ = model(report)
    assert weights[0][0] == 0 and sum(map(sum, weights)) == pytest.approx(1)
    assert weights[1][0] == pytest.approx(1 / 3)


def test_paired_block_estimator_keeps_rotations_together_and_uses_correct_units():
    config = {"seeds": [1, 2], "dealsPerSeed": 2, "heroCanonicalSeats": list(range(6)),
              "bootstrapSeed": 987, "bootstrapReplicates": 200}
    rows = [{"pool": "test", "seed": seed, "deal": deal, "heroSeat": seat,
             "policy": policy, "payoffChips": (100 if policy == "sixmax" else 0) + 10 * seat}
            for seed in config["seeds"] for deal in range(2) for seat in range(6)
            for policy in ("sixmax", "fish")]
    summary = paired_summary(rows, config, "test", "fish")
    assert summary["pairedDeltaBb100"] == 100
    assert summary["exploratory95IntervalBb100"] == [100, 100]
    assert summary["dealBlocks"] == 4 and summary["independentSeeds"] == 2
    same = deepcopy(rows)
    for row in same:
        row["payoffChips"] = 100
    assert paired_summary(same, config, "test", "fish")["pairedDeltaBb100"] == 0


def test_public_source_is_pinned_and_original_random_branch_is_preserved():
    source = verify_sources()
    assert source["license"] == "MIT" and len(source["files"]) == 9
    policy = PublicPolicy("random")

    class FixedRandom:
        @staticmethod
        def random():
            return .5

        @staticmethod
        def randrange(low, high):
            return low

    policy.player.declare_action.__globals__["rand"] = FixedRandom()
    actions = [{"action": "fold", "amount": 0}, {"action": "call", "amount": 100},
               {"action": "raise", "amount": {"min": 200, "max": 10000}}]
    assert policy.player.declare_action(actions, [], {}) == ("raise", 200)
    # Upstream uses two equal thresholds by default: don't silently repair its zero call branch.


def test_public_bridge_receives_own_public_observation_only():
    oracle = RuleOracle()
    try:
        request = oracle.request()
        policy = PublicPolicy("fish")
        assert policy.decide(request, 123)["action"] == {"kind": "call"}
        request["opponentCards"] = ["As", "Ad"]
        with pytest.raises(ValueError, match="strict_request_fields"):
            policy.decide(request, 123)
    finally:
        oracle.close()
