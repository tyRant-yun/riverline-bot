"""Exact, offline policy conditioning. Engineering coverage, not Bot strength evidence."""

from copy import deepcopy
from itertools import combinations
import json
from pathlib import Path
import shutil
import subprocess
import sys
from time import perf_counter, sleep

import pytest

from adapters.riverline import review_ranges as review
from hu_bot.v2_runtime import V2Runtime
from sixmax_bot.runtime import Runtime


ROOT = Path(__file__).resolve().parents[1]
UUID = "00000000-0000-4000-8000-000000000001"


@pytest.fixture(scope="module")
def packages(tmp_path_factory):
    result = {}
    for provider, source, origin in (
        (review.HU_PROVIDER, "adapters/riverline/source.json", ROOT / "submission"),
        (review.SIXMAX_PROVIDER, "adapters/riverline_sixmax/source.json", ROOT),
    ):
        package = tmp_path_factory.mktemp("review-release") / "package"
        manifest = json.loads((ROOT / source).read_bytes())
        for name in manifest["files"]:
            target = package / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(origin / name, target)
        (package / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        result[provider] = package
    return result


def hu_request(depth=100):
    chips = depth * 100
    return {
        "contract": "riverline-bot/2", "requestId": UUID, "handId": UUID,
        "sessionId": UUID, "revision": 0, "sequence": 0, "playerId": "unknown-bot",
        "originPlayers": 2, "actor": 1, "dealerSeat": 1, "street": 0,
        "stacks": [chips - 100, chips - 50], "startingStacks": [chips, chips],
        "bets": [100, 50], "active": [True, True], "pot": 150,
        "smallBlind": 50, "bigBlind": 100, "handIndex": 1, "history": [], "board": [],
        "legal": [{"kind": "fold"}, {"kind": "call", "amount": 50},
                  {"kind": "raise", "min": 200, "max": chips}],
        "seed": "review-policy-parity", "budgetMs": 500,
    }


def sixmax_request():
    request = hu_request()
    request.update(originPlayers=6, actor=2, dealerSeat=5,
                   stacks=[9950, 9900, 10000, 10000, 10000, 10000],
                   startingStacks=[10000] * 6, bets=[50, 100, 0, 0, 0, 0], active=[True] * 6,
                   legal=[{"kind": "fold"}, {"kind": "call", "amount": 100},
                          {"kind": "raise", "min": 200, "max": 10000}])
    return request


def observation(request, action, provider=review.HU_PROVIDER, fallback=None):
    return {"request": request, "action": action, "executed": provider, "fallback": fallback}


def payload(rows=(), provider=review.HU_PROVIDER, dead=(), seconds=30):
    return {"provider": provider, "deadCards": list(dead),
            "observations": list(rows), "maxSeconds": seconds}


def replay(packages, data):
    return review.replay(data, packages[review.HU_PROVIDER], packages[review.SIXMAX_PROVIDER])


def wire(packages, data):
    result = subprocess.run(
        [sys.executable, "-B", str(ROOT / "adapters/riverline/review_ranges.py"),
         "--hu-package", str(packages[review.HU_PROVIDER]),
         "--sixmax-package", str(packages[review.SIXMAX_PROVIDER])],
        input=json.dumps(data) + "\n", capture_output=True, text=True, timeout=35,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert result.returncode == 0, result.stderr
    assert len(result.stdout.splitlines()) == 1, result.stdout
    return json.loads(result.stdout)


def assert_unavailable(result, reason=None):
    assert result["status"] == "unavailable", result
    assert not ({"weights", "candidateCount", "steps", "snapshots"} & result.keys())
    if reason:
        assert result["reason"] == reason, result


def test_no_observations_means_all_unknown_combos_not_a_selected_class_prior(packages):
    result = replay(packages, payload())
    assert result["status"] == "available", result
    assert result["candidateCount"] == len(result["weights"]) == 1326
    assert set(result["weights"].values()) == {1}
    assert result["steps"] == [] and result["method"] == "uniform-prior-no-own-actions"
    source = json.loads((ROOT / "adapters/riverline/source.json").read_bytes())
    assert result["sourceHash"] == review.canonical_hash(source)
    assert len(result["sourceHash"]) == 64
    assert [s["kind"] for s in result["snapshots"]] == ["prior", "board"]
    assert all(s["board"] == [] and s["street"] == 0 for s in result["snapshots"])
    assert all(len(s["combos"]) == 1326 for s in result["snapshots"])
    dead = ["2c", "3d", "7h", "9s", "Jc"]
    blocked = replay(packages, payload(dead=dead))
    assert blocked["candidateCount"] == 1081
    assert all(not (set((c[:2], c[2:])) & set(dead)) for c in blocked["weights"])
    prior, final = blocked["snapshots"]
    assert len(prior["combos"]) == 1326 and "2cAd" in prior["combos"]
    assert final == {"kind": "board", "street": 3, "board": dead,
                     "combos": list(blocked["weights"])}
    sixmax = replay(packages, payload(provider=review.SIXMAX_PROVIDER))
    assert sixmax["candidateCount"] == 1326
    assert sixmax["method"] == "uniform-prior-no-own-actions"


@pytest.mark.parametrize("depth", [100, 50, 30, 20])
def test_hu_replay_matches_actual_runtime_legalization_at_four_depths(packages, depth):
    request = hu_request(depth)
    # Fix the known public legal menu. This must match actual raise-to output,
    # not just a coarse "raises" hand class or a policy label before legalization.
    runtime = V2Runtime()
    runtime.reset(UUID, 100, 1000)
    runtime.set_hand_start_stacks(1, request["startingStacks"])
    known = (("As", "Ad"), ("7h", "2c"), ("Kh", "Qh"), ("5s", "4s"))
    actual = []
    try:
        for combo in known:
            candidate = {**request, "ownCards": list(combo)}
            action = runtime.decide(review.hu_raw(candidate)).to_dict()
            assert runtime.last_trace["fallback_reason"] is None
            actual.append({"kind": action["action"],
                           **({"amount": action["amount"]} if action["action"] == "raise" else {})})
    finally:
        runtime._policy_executor.shutdown(wait=True, cancel_futures=True)
    assert actual[0]["kind"] in {"call", "raise"}
    if actual[0]["kind"] == "raise":
        assert 200 <= actual[0]["amount"] <= depth * 100
    data = payload([observation(request, actual[0])], dead=["2s", "3s", "8s"])
    result = replay(packages, data)
    assert result["status"] == "available", result
    assert 0 < result["candidateCount"] < 1176
    assert result["method"] == "deterministic-policy-replay"
    assert result["steps"] == [{"sequence": 0, "street": 0,
                                "candidateCountBefore": 1176,
                                "candidateCount": result["candidateCount"]}]
    for combo, action in zip(known, actual, strict=True):
        key = "".join(sorted(combo, key=review.DECK.index))
        assert (key in result["weights"]) == (action == actual[0])
    # The caller's real ownCards field is overwritten, even when malformed.
    data["observations"][0]["request"]["ownCards"] = {"must": "never be read"}
    assert replay(packages, data) == result


def test_hu_cli_matches_live_worker_action_and_exits_after_one_result(packages):
    request = {**hu_request(20), "ownCards": ["As", "Ad"]}
    process = subprocess.run(
        [sys.executable, "-B", str(ROOT / "adapters/riverline/worker.py"),
         str(packages[review.HU_PROVIDER])],
        input=json.dumps(request) + "\n", capture_output=True, text=True, timeout=10,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert process.returncode == 0, process.stderr
    frames = [json.loads(line) for line in process.stdout.splitlines()]
    assert frames[1]["ok"] and frames[1]["reply"]["fallback"] is None
    action = frames[1]["reply"]["action"]
    request.pop("ownCards")
    result = wire(packages, payload([observation(request, action)]))
    assert result["status"] == "available" and "AdAs" in result["weights"], result


@pytest.mark.parametrize("damage", ["version", "bytes", "forged-fingerprint", "bytecode", "extra-module"])
def test_changed_or_wrong_version_packages_cannot_supply_a_range(packages, tmp_path, damage):
    package = tmp_path / "damaged"
    shutil.copytree(packages[review.HU_PROVIDER], package)
    manifest = json.loads((package / "manifest.json").read_bytes())
    if damage == "version":
        manifest["version"] = "2.2.3"
    elif damage in ("bytes", "forged-fingerprint"):
        path = package / "hu_bot/v2_policy.py"
        path.write_bytes(path.read_bytes() + b"\n# changed\n")
        if damage == "forged-fingerprint":
            import hashlib
            manifest["files"]["hu_bot/v2_policy.py"] = hashlib.sha256(path.read_bytes()).hexdigest()
    elif damage == "bytecode":
        target = package / "hu_bot/__pycache__"
        target.mkdir()
        (target / "v2_policy.cpython-313.pyc").write_bytes(b"unverified cached module")
    else:
        (package / "hu_bot/unexpected.py").write_text("raise AssertionError('must not execute')")
    (package / "manifest.json").write_text(json.dumps(manifest))
    result = review.replay(payload(), package)
    assert_unavailable(result)
    assert result["reason"] in {"package_manifest_mismatch", "package_fingerprint_mismatch",
                                "package_file_set_mismatch"}


@pytest.mark.parametrize("provider", [review.HU_PROVIDER, review.SIXMAX_PROVIDER])
def test_observed_execution_version_and_fallback_must_match(packages, provider):
    request = hu_request() if provider == review.HU_PROVIDER else sixmax_request()
    row = observation(request, {"kind": "raise", "amount": 250}, provider)
    row["executed"] = "baseline"
    assert_unavailable(replay(packages, payload([row], provider)), "executed_provider_mismatch")
    row["executed"] = provider
    for fallback in ("timeout", "policy_error", "", "size_capped" if provider == review.HU_PROVIDER else "local_deadline"):
        row["fallback"] = fallback
        assert_unavailable(replay(packages, payload([row], provider)), "historical_fallback")


def test_future_known_cards_only_remove_candidates_never_enter_past_policy_context(packages, monkeypatch):
    request = hu_request()
    data = payload([observation(request, {"kind": "raise", "amount": 250})])
    baseline = replay(packages, data)
    seen = []
    real = review.hu_action

    def spy(modules, candidate, deadline):
        seen.append(deepcopy(candidate))
        assert candidate["board"] == [] and candidate["history"] == []
        assert not ({"deadCards", "futureBoard", "opponentCards"} & candidate.keys())
        return real(modules, candidate, deadline)

    monkeypatch.setattr(review, "hu_action", spy)
    dead = ["2c", "7d", "9h", "Ts", "Qh"]
    data["deadCards"] = dead
    result = replay(packages, data)
    assert result["status"] == "available", result
    expected = {combo: 1 for combo in baseline["weights"]
                if not ({combo[:2], combo[2:]} & set(dead))}
    assert result["weights"] == expected and len(seen) == 1326
    assert result["snapshots"][:-1] == baseline["snapshots"][:-1]
    assert any(set((c[:2], c[2:])) & set(dead)
               for c in result["snapshots"][1]["combos"])
    assert "ownCards" not in request  # no mutation of the caller's observation


def test_future_history_or_mixed_observation_identity_is_rejected(packages):
    request = hu_request()
    request["history"] = [{"actor": 0, "kind": "check", "street": 1}]
    request["sequence"] = 1
    assert_unavailable(replay(packages, payload([
        observation(request, {"kind": "raise", "amount": 250})])), "invalid_history")
    first = hu_request()
    second = deepcopy(first)
    second["sequence"] = 2
    second["history"] = [{"actor": 1, "kind": "call", "street": 0},
                         {"actor": 0, "kind": "check", "street": 0}]
    second["handIndex"] = 2
    assert_unavailable(replay(packages, payload([
        observation(first, {"kind": "call"}),
        observation(second, {"kind": "call"})])), "observation_identity_changed")


@pytest.mark.parametrize("board,current", [
    (["2c", "3d", "7h"], []),
    (["2c", "3d", "7h"], ["3d", "2c", "7h", "9s"]),
    (["2c", "3d", "7h"], ["2c", "3d", "8h", "9s", "Jc"]),
])
def test_historical_board_must_be_an_ordered_prefix_of_current_board(packages, board, current):
    request = hu_request()
    request.update(street=1, board=board)
    assert_unavailable(replay(packages, payload([
        observation(request, {"kind": "call"})], dead=current)),
        "observation_board_not_current_prefix")


@pytest.mark.parametrize("dead", [["As"], ["As", "Ad"], list(review.DECK), ["As"] * 3])
def test_dead_cards_are_only_the_current_public_board(packages, dead):
    assert_unavailable(replay(packages, payload(dead=dead)), "invalid_dead_cards")


def legacy_weights(packages, data):
    """Independent original replay: block the final board before all actions."""
    provider = data["provider"]
    candidates = list(combinations((c for c in review.DECK if c not in data["deadCards"]), 2))
    rows = review.observations(data["observations"], provider, candidates[0])
    package, source = review.verify_package(packages[provider], provider)
    deadline = perf_counter() + 30
    with review.policy_modules(package, source) as modules:
        reference = modules.Reference() if provider == review.SIXMAX_PROVIDER else None
        for request, observed, fallback in rows:
            retained = []
            for combo in candidates:
                request["ownCards"] = list(combo)
                actual = (review.hu_action(modules, request, deadline)
                          if provider == review.HU_PROVIDER else
                          review.sixmax_action(modules, reference, request, deadline))
                if actual == (observed, fallback):
                    retained.append(combo)
            candidates = retained
    return {"".join(c): 1 for c in candidates}


def test_multiple_public_actions_filter_in_order_before_the_postflop_work(packages, monkeypatch):
    first = hu_request()
    second = deepcopy(first)
    second.update(street=1, sequence=3, board=["2c", "3d", "7h"], pot=200,
                  stacks=[9900, 9900], bets=[0, 0],
                  history=[{"actor": 1, "kind": "call", "street": 0},
                           {"actor": 0, "kind": "check", "street": 0},
                           {"actor": 0, "kind": "check", "street": 1}],
                  legal=[{"kind": "check"}, {"kind": "raise", "min": 100, "max": 9900}])
    runtime = V2Runtime()
    runtime.reset(UUID, 100, 1000)
    runtime.set_hand_start_stacks(1, first["startingStacks"])
    try:
        chosen = []
        for request in (first, second):
            action = runtime.decide(review.hu_raw({**request, "ownCards": ["As", "Ad"]})).to_dict()
            assert runtime.last_trace["fallback_reason"] is None
            chosen.append({"kind": action["action"],
                           **({"amount": action["amount"]} if action["action"] == "raise" else {})})
    finally:
        runtime._policy_executor.shutdown(wait=True, cancel_futures=True)
    assert chosen[0] == {"kind": "call"}
    seen = []
    real = review.hu_action

    def spy(modules, request, deadline):
        seen.append((request["sequence"], tuple(request["ownCards"])))
        return real(modules, request, deadline)

    monkeypatch.setattr(review, "hu_action", spy)
    current_board = second["board"] + ["9s", "Jc"]
    data = payload([observation(first, chosen[0]), observation(second, chosen[1])],
                   dead=current_board)
    result = replay(packages, data)
    assert result["status"] == "available" and "AdAs" in result["weights"], result
    steps = result["steps"]
    assert len(steps) == 2 and steps[0]["candidateCountBefore"] == 1081
    assert steps[1]["candidateCountBefore"] == steps[0]["candidateCount"] < 1081
    assert steps[1]["candidateCount"] == result["candidateCount"]
    assert [seq for seq, _ in seen] == sorted(seq for seq, _ in seen)
    snapshots = result["snapshots"]
    assert [s["kind"] for s in snapshots] == ["prior", "action", "board", "action", "board"]
    assert [s["street"] for s in snapshots] == [0, 0, 1, 1, 3]
    assert [s.get("sequence") for s in snapshots] == [None, 0, 3, 3, None]
    assert [s["board"] for s in snapshots] == [[], [], second["board"], second["board"],
                                              current_board]
    assert sum(seq == 0 for seq, _ in seen) == 1326
    assert sum(seq == 3 for seq, _ in seen) == len(snapshots[2]["combos"])
    for prior, current in zip(snapshots, snapshots[1:]):
        assert set(current["combos"]) <= set(prior["combos"])
        assert all(not (set((c[:2], c[2:])) & set(current["board"]))
                   for c in current["combos"])
    assert set(snapshots[2]["combos"]) == {
        c for c in snapshots[1]["combos"] if not (set((c[:2], c[2:])) & set(second["board"]))}
    assert set(snapshots[-1]["combos"]) == set(result["weights"])
    assert any(set((c[:2], c[2:])) & set(current_board)
               for c in snapshots[1]["combos"])
    # The later board excludes impossible hands but never enters preflop features.
    assert first["board"] == [] and "ownCards" not in first and "ownCards" not in second
    monkeypatch.setattr(review, "hu_action", real)
    assert result["weights"] == legacy_weights(packages, data)


def test_zero_reach_is_not_replaced_with_a_uniform_range(packages):
    result = replay(packages, payload([
        observation(hu_request(), {"kind": "raise", "amount": 251})]))
    assert_unavailable(result, "zero_reach")


def test_final_board_zero_reach_never_returns_historical_snapshots(packages, monkeypatch):
    def only_future_blocked(_modules, request, _deadline):
        return {"kind": "call" if "2c" in request["ownCards"] else "fold"}, None

    monkeypatch.setattr(review, "hu_action", only_future_blocked)
    data = payload([observation(hu_request(), {"kind": "call"})], dead=["2c", "3d", "7h"])
    assert_unavailable(replay(packages, data), "zero_reach")


def test_mid_replay_error_and_deadline_never_publish_partial_weights(packages, monkeypatch):
    data = payload([observation(hu_request(), {"kind": "raise", "amount": 250})])
    calls = []

    def fail_later(*_):
        calls.append(1)
        if len(calls) > 2:
            raise RuntimeError("synthetic failure after accepted candidates")
        return {"kind": "raise", "amount": 250}, None

    monkeypatch.setattr(review, "hu_action", fail_later)
    assert_unavailable(replay(packages, data), "policy_replay_failed")
    assert len(calls) == 3

    def late(*_):
        sleep(.03)
        return {"kind": "raise", "amount": 250}, None

    monkeypatch.setattr(review, "hu_action", late)
    data["maxSeconds"] = .02
    assert_unavailable(replay(packages, data), "deadline_exceeded")
    data["maxSeconds"] = .0001
    assert_unavailable(wire(packages, data), "deadline_exceeded")


def test_supervisor_kills_a_policy_process_that_never_returns(monkeypatch):
    class StalledProcess:
        returncode = None
        calls = 0

        def communicate(self, *_args, **_kwargs):
            self.calls += 1
            if self.calls == 1:
                raise subprocess.TimeoutExpired("policy process", 30)
            return b"", b""

        def kill(self):
            self.returncode = -9

        def poll(self):
            return self.returncode

    process = StalledProcess()
    monkeypatch.setattr(review.subprocess, "Popen", lambda *_a, **_k: process)
    result = review.run_bounded(payload())
    assert_unavailable(result, "deadline_exceeded")
    assert process.returncode == -9 and process.calls == 2


@pytest.mark.parametrize("seconds", [0, -1, 30.001, True, float("inf"), float("nan")])
def test_replay_and_supervisor_enforce_the_same_30_second_budget(packages, seconds):
    data = payload(seconds=seconds)
    assert_unavailable(replay(packages, data), "invalid_max_seconds")
    assert_unavailable(review.run_bounded(data), "invalid_max_seconds")


def test_sixmax_rfi_full_unknown_deck_matches_actual_versioned_runtime(packages):
    request = sixmax_request()
    runtime = Runtime()
    expected = {}
    for combo in combinations(review.DECK, 2):
        result = runtime.decide({**request, "ownCards": list(combo)})
        assert result.fallback is None
        if result.action == {"kind": "raise", "amount": 250}:
            expected["".join(combo)] = 1
    result = replay(packages, payload([
        observation(request, {"kind": "raise", "amount": 250}, review.SIXMAX_PROVIDER)],
        review.SIXMAX_PROVIDER))
    assert result["status"] == "available", result
    assert result["weights"] == expected and 0 < len(expected) < 1326
    assert result["steps"][0]["candidateCountBefore"] == 1326
    assert "AdAs" in expected and "2c7h" not in expected


def test_sixmax_full_model_uses_global_deadline_and_unmodified_sample_budget(packages, monkeypatch):
    first = sixmax_request()
    first.update(actor=0, sequence=4, pot=550, stacks=[9950, 9900] + [9900] * 4,
                 bets=[50] + [100] * 5,
                 history=[{"actor": i, "kind": "call", "street": 0} for i in (2, 3, 4, 5)],
                 legal=[{"kind": "fold"}, {"kind": "call", "amount": 50},
                        {"kind": "raise", "min": 200, "max": 10000}])
    request = sixmax_request()
    request.update(actor=0, street=1, board=["2c", "3d", "7h"], sequence=6,
                   stacks=[9900] * 6, bets=[0] * 6, pot=600,
                   history=[{"actor": i, "kind": "call" if i != 1 else "check", "street": 0}
                            for i in (2, 3, 4, 5, 0, 1)],
                   legal=[{"kind": "check"}, {"kind": "raise", "min": 100, "max": 9900}])
    real = review.sixmax_action
    seen = []

    def spy(modules, reference, candidate, deadline):
        if candidate["street"] == 0:
            # Isolate the costly real postflop call behind one reached combo.
            return {"kind": "call" if set(candidate["ownCards"]) == {"As", "Ad"}
                    else "fold"}, None
        assert reference.model["samples"] == 192
        assert deadline - perf_counter() > 20  # never the live per-turn 490ms bound
        action, fallback = real(modules, reference, candidate, deadline)
        seen.append((action, fallback))
        return action, fallback

    monkeypatch.setattr(review, "sixmax_action", spy)
    result = replay(packages, payload([
        observation(first, {"kind": "call"}, review.SIXMAX_PROVIDER),
        observation(request, {"kind": "raise", "amount": 300}, review.SIXMAX_PROVIDER)],
        review.SIXMAX_PROVIDER, dead=request["board"]))
    assert seen == [({"kind": "raise", "amount": 300}, None)]
    assert result["status"] == "available" and result["weights"] == {"AdAs": 1}, result


def test_sixmax_size_capped_is_matched_as_part_of_the_policy(packages):
    # Exercise legalize's deterministic cap through the actual RFI policy.
    request = sixmax_request()
    request["legal"][-1]["max"] = 220
    result = replay(packages, payload([
        observation(request, {"kind": "raise", "amount": 220}, review.SIXMAX_PROVIDER,
                    "size_capped")], review.SIXMAX_PROVIDER))
    assert result["status"] == "available" and "AdAs" in result["weights"], result
    assert_unavailable(replay(packages, payload([
        observation(request, {"kind": "raise", "amount": 220}, review.SIXMAX_PROVIDER)],
        review.SIXMAX_PROVIDER)), "zero_reach")


def test_cli_rejects_duplicate_keys_and_has_no_ready_or_partial_frames(packages):
    result = subprocess.run(
        [sys.executable, "-B", str(ROOT / "adapters/riverline/review_ranges.py")],
        input='{"provider":"a","provider":"b"}\n',
        capture_output=True, text=True, timeout=5,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert result.returncode == 0 and len(result.stdout.splitlines()) == 1
    assert_unavailable(json.loads(result.stdout), "duplicate_json_key")
    prior = wire(packages, payload())
    assert prior["status"] == "available" and prior["candidateCount"] == 1326
