"""Request boundary rejects forged/publicly inconsistent observations."""

from copy import deepcopy

import pytest

from lab.sixmax.rules_probe import RuleOracle
from sixmax_bot.contracts import validate_request
from sixmax_bot.context import capture


@pytest.fixture(scope="module")
def oracle():
    rules = RuleOracle()
    yield rules
    rules.close()


@pytest.mark.parametrize("field", ["deck", "holes", "opponentCards", "futureBoard", "answer", "diagnostics"])
def test_private_or_future_fields_rejected(oracle, field):
    request = oracle.request()
    request[field] = []
    with pytest.raises(ValueError, match="strict_request_fields"):
        validate_request(request)


@pytest.mark.parametrize("patch", [
    {"contract": "riverline-bot/1"}, {"originPlayers": 2}, {"actor": True},
    {"dealerSeat": 6}, {"budgetMs": 0}, {"budgetMs": 1001}, {"pot": 150.0},
    {"startingStacks": [2000] * 6}, {"stacks": [10000] * 6}, {"bets": [False] * 6},
    {"active": [1] * 6}, {"ownCards": ["As", "As"]}, {"board": ["2c"]},
    {"sequence": 1}, {"requestId": "not-a-uuid"},
    {"legal": [{"kind": "call", "amount": 99}]},
    {"legal": [{"kind": "check"}]},
    {"legal": [{"kind": "raise", "min": 200, "max": 10001}]},
    {"legal": [{"kind": "fold"}, {"kind": "fold"}]},
    {"legal": [{"kind": "raise", "min": True, "max": 10000}]},
])
def test_malformed_request_rejected(oracle, patch):
    request = oracle.request()
    request.update(patch)
    with pytest.raises((ValueError, TypeError)):
        validate_request(request)


def test_history_privacy_and_full_public_ledger(oracle):
    request = oracle.request([{"actor": 2, "kind": "raise", "amount": 250}])
    leaked = deepcopy(request)
    leaked["history"][0]["privateCards"] = ["As", "Ad"]
    with pytest.raises(ValueError):
        validate_request(leaked)
    for patch in ({"actor": 3}, {"amount": 251}, {"kind": "check"}):
        forged = deepcopy(request)
        forged["history"][0].update(patch)
        with pytest.raises(ValueError):
            capture(validate_request(forged))
    obs = validate_request(request)
    request["stacks"][0] = 0
    assert obs.stacks[0] == 9950  # the boundary owns immutable copies
