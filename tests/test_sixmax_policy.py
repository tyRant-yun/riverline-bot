"""Behavior and independent card oracle; these tests do not measure playing strength."""

from copy import deepcopy
from dataclasses import replace
from itertools import combinations
import json
from pathlib import Path
import random

import pytest
from treys import Card, Evaluator

from lab.sixmax.rules_probe import RuleOracle, fixed_deck, passive_to_street
from sixmax_bot.cards import evaluate, hand_class, personal_strong
from sixmax_bot.contracts import DECK, validate_request
from sixmax_bot.context import capture
from sixmax_bot.postflop import choose_postflop
from sixmax_bot.preflop import Intent
from sixmax_bot.reference import CLASSES, Reference
from sixmax_bot.runtime import Runtime, legalize


@pytest.fixture(scope="module")
def oracle():
    rules = RuleOracle()
    yield rules
    rules.close()


def test_all_1326_combos_and_six_complete_frequency_tables():
    table = Reference()
    frequencies = {name: 0 for name in CLASSES}
    for combo in combinations(sorted(DECK), 2):
        frequencies[hand_class(combo)] += 1
    assert len(frequencies) == 169 and sum(frequencies.values()) == 1326
    for name, count in frequencies.items():
        assert count == (6 if len(name) == 2 else 4 if name.endswith("s") else 12)
    assert len(table.nodes) == 6
    for node in table.nodes.values():
        for combo in CLASSES:
            assert sum(a["frequenciesByClass"][combo] for a in node["actions"]) == 1


def test_card_ordering_matches_treys_on_900_independent_hands():
    rng = random.Random(187)
    evaluator = Evaluator()
    for size in (5, 6, 7):
        own, oracle = [], []
        for _ in range(300):
            cards = rng.sample(sorted(DECK), size)
            own.append(evaluate(cards))
            oracle.append(evaluator.evaluate([Card.new(c) for c in cards[:2]],
                                              [Card.new(c) for c in cards[2:]]))
        for a in range(300):
            b = (a + 1) % 300
            assert (own[a] > own[b]) == (oracle[a] < oracle[b])
            assert (own[a] == own[b]) == (oracle[a] == oracle[b])


@pytest.mark.parametrize("hole,board,strong", [
    (["As", "Ad"], ["Ah", "7c", "2d"], True),
    (["As", "Kd"], ["Ah", "Kc", "2d"], True),
    (["As", "Kd"], ["7h", "7c", "7d"], False),
    (["As", "Kd"], ["7h", "7c", "2d", "2s", "3h"], False),
    (["As", "Kd"], ["2h", "3c", "4d", "5s", "6h"], False),
    (["Ah", "Kh"], ["Qh", "Jh", "Th"], True),
    (["As", "Kd"], ["7h", "7c", "7d", "7s", "3h"], False),
    (["As", "Ad"], ["7h", "7c", "7d"], True),
])
def test_personal_hand_features_exclude_board_only(hole, board, strong):
    assert personal_strong(hole, board) is strong


def test_six_position_opens_and_non_opens(oracle):
    runtime = Runtime()
    actions = []
    for actor in (2, 3, 4, 5, 0, 1):
        for dealer in range(6):
            cards = ["7s", "6s"] if actor in (2, 5) else ["As", "Ad"]
            result = runtime.decide(oracle.request(actions, fixed_deck({actor: cards}), dealer))
            expected = "fold" if actor == 2 else "check" if actor == 1 else "raise"
            assert result.action["kind"] == expected
            if expected == "raise":
                assert result.action["amount"] == (300 if actor == 0 else 250)
        actions.append({"actor": actor, "kind": "call" if actor == 0 else "fold"})
    result = runtime.decide(oracle.request(deck=fixed_deck({2: ["7s", "7h"]})))
    assert result.action == {"kind": "raise", "amount": 250}


def test_single_open_closing_defense_and_multiway_price_model(oracle):
    runtime = Runtime()
    opened = [{"actor": 2, "kind": "raise", "amount": 250}]
    bb = opened + [{"actor": a, "kind": "fold"} for a in (3, 4, 5, 0)]
    for cards, expected in ((["Ks", "Kd"], {"kind": "raise", "amount": 1000}),
                             (["Qs", "Qd"], {"kind": "raise", "amount": 1000})):
        result = runtime.decide(oracle.request(bb, fixed_deck({1: cards})))
        assert result.action == expected and result.fallback is None
    btn = [{"actor": 2, "kind": "fold"}, {"actor": 3, "kind": "raise", "amount": 250},
           {"actor": 4, "kind": "fold"}]
    assert runtime.decide(oracle.request(btn, fixed_deck({5: ["Ks", "Kd"]}))).action == {
        "kind": "raise", "amount": 750}
    multi = opened + [{"actor": 3, "kind": "call"},
                      *[{"actor": a, "kind": "fold"} for a in (4, 5, 0)]]
    result = runtime.decide(oracle.request(multi, fixed_deck({1: ["Qs", "Qd"]})))
    assert result.action == {"kind": "call"} and result.fallback is None
    assert result.trace["model"]["assumption"] == "joint-uniform-correlated-continuation-v1"
    for price in (301, 400):
        actions = [{"actor": 2, "kind": "raise", "amount": price}]
        result = runtime.decide(oracle.request(actions, fixed_deck({3: ["Ks", "Kd"]})))
        assert result.fallback is None and result.action["kind"] in ("call", "raise")


def test_aa_continuation_and_short_allin_never_invents_raise(oracle):
    runtime = Runtime()
    actions = [{"actor": 2, "kind": "raise", "amount": 250},
               {"actor": 3, "kind": "raise", "amount": 1000},
               {"actor": 4, "kind": "raise", "amount": 2200},
               {"actor": 5, "kind": "raise", "amount": 5000}]
    assert runtime.decide(oracle.request(actions, fixed_deck({0: ["As", "Ad"]}))).action == {
        "kind": "raise", "amount": 10000}
    jam = [{"actor": 2, "kind": "raise", "amount": 10000}]
    assert runtime.decide(oracle.request(jam, fixed_deck({3: ["As", "Ad"]}))).action == {"kind": "call"}
    deck = fixed_deck({0: ["As", "Ad"]})
    actions, _ = passive_to_street(oracle, 1, deck)
    actions += [{"actor": 0, "kind": "raise", "amount": 9700},
                {"actor": 1, "kind": "raise", "amount": 9900},
                *[{"actor": a, "kind": "fold"} for a in (2, 3, 4, 5)]]
    request = oracle.request(actions, deck)
    result = runtime.decide(request)
    assert result.action["kind"] in {a["kind"] for a in request["legal"]}
    assert result.action["kind"] != "raise"


def test_postflop_value_small_call_and_reraise_boundary(oracle):
    runtime = Runtime()
    deck = fixed_deck({0: ["As", "Ad"]}, ["Ah", "7c", "2d"])
    actions, _ = passive_to_street(oracle, 1, deck)
    assert runtime.decide(oracle.request(actions, deck)).action == {"kind": "raise", "amount": 300}
    deck = fixed_deck({1: ["As", "Ad"]}, ["Ah", "7c", "2d"])
    actions, _ = passive_to_street(oracle, 1, deck)
    actions.append({"actor": 0, "kind": "raise", "amount": 150})
    assert runtime.decide(oracle.request(actions, deck)).action == {"kind": "call"}
    actions.append({"actor": 1, "kind": "raise", "amount": 450})
    result = runtime.decide(oracle.request(actions, deck))
    assert result.fallback is None and result.action["kind"] in ("call", "fold")
    assert "callQChips" in result.trace["model"]


def test_board_only_and_dry_sidepot_do_not_bet(oracle):
    runtime = Runtime()
    deck = fixed_deck({0: ["As", "Kd"]}, ["2h", "3c", "4d", "5s", "6h"])
    actions, _ = passive_to_street(oracle, 3, deck)
    assert runtime.decide(oracle.request(actions, deck)).action == {"kind": "check"}
    # Authoritative menu can remove betting even for AA/strong hands.
    obs = validate_request(oracle.request())
    action, fallback = legalize(obs, Intent("raise", "test", 10001))
    assert action == {"kind": "raise", "amount": 10000} and fallback == "size_capped"
    action, fallback = legalize(obs, Intent("raise", "test", 199))
    assert action == {"kind": "fold"} and fallback == "size_below_min"

    # Unit-level guard: even a permissive menu must not create an uncontested dry-side bet.
    deck = fixed_deck({0: ["As", "Ad"]}, ["Ah", "7c", "2d"])
    actions, _ = passive_to_street(oracle, 1, deck)
    ctx = capture(validate_request(oracle.request(actions, deck)))
    dry = replace(ctx, stacks=(ctx.stacks[0], 0, 0, 0, 0, 0))
    assert choose_postflop(dry).kind == "check"


def test_deadline_policy_failure_and_deterministic_retry(oracle, monkeypatch):
    request = oracle.request()
    request["budgetMs"] = 1
    result = Runtime().decide(request)
    assert result.fallback == "local_deadline" and result.action == {"kind": "fold"}
    request["budgetMs"] = 300
    runtime = Runtime()
    first = runtime.decide(request)
    runtime.decide(oracle.request(player_id="another-private-player"))
    assert runtime.decide(request).action == first.action
    assert not hasattr(runtime, "instances") and "ownCards" not in first.trace
    monkeypatch.setattr("sixmax_bot.runtime.choose_preflop", lambda *_: (_ for _ in ()).throw(ValueError()))
    assert runtime.decide(request).fallback == "policy_error"


def test_modified_reference_data_rejected(tmp_path):
    source = Path(__file__).resolve().parents[1] / "sixmax_bot/data/reference-100bb-v1.json"
    data = json.loads(source.read_text())
    corrupt = deepcopy(data)
    corrupt["nodes"][0]["actions"][0]["raiseToChips"] = 999
    target = tmp_path / "corrupt.json"
    target.write_text(json.dumps(corrupt))
    with pytest.raises(ValueError, match="reference_hash"):
        Reference(target)
