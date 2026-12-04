"""The product adapter preserves public starting stacks and legacy request rules."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def request(depth, version=2):
    chips = depth * 100
    payload = {
        "contract": f"riverline-bot/{version}",
        "requestId": str(uuid4()), "handId": str(uuid4()), "sessionId": str(uuid4()),
        "revision": 0, "sequence": 0, "playerId": "hero-independent-opponent",
        "originPlayers": 2, "actor": 1, "dealerSeat": 1, "street": 0,
        "ownCards": ["As", "Ad"], "board": [],
        "stacks": [chips - 100, chips - 50], "bets": [100, 50],
        "active": [True, True], "pot": 150, "smallBlind": 50, "bigBlind": 100,
        "handIndex": 1, "history": [],
        "legal": [{"kind": "fold"}, {"kind": "call", "amount": 50},
                  {"kind": "raise", "min": 200, "max": chips}],
        "seed": "depth-adapter-check", "budgetMs": 500,
    }
    if version == 2:
        payload["startingStacks"] = [chips, chips]
    return payload


def run(tmp_path, requests):
    core = tmp_path / "core"
    manifest = json.loads((ROOT / "adapters/riverline/source.json").read_text())
    for name in manifest["files"]:
        target = core / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / "submission" / name, target)
    (core / "manifest.json").write_text(json.dumps(manifest))
    result = subprocess.run(
        [sys.executable, str(ROOT / "adapters/riverline/worker.py"), str(core)],
        input="".join(json.dumps(r) + "\n" for r in requests),
        capture_output=True, text=True, check=True, timeout=20,
    )
    frames = [json.loads(line) for line in result.stdout.splitlines()]
    assert frames[0]["ready"] and frames[0]["contract"] == "riverline-bot/2"
    return frames[1:]


def test_v2_adapter_runs_four_depths_and_v1_golden_semantics(tmp_path):
    requests = [request(depth) for depth in [100, 50, 30, 20]] + [request(100, 1)]
    for sent, result in zip(requests, run(tmp_path, requests), strict=True):
        assert result["ok"], result
        reply = result["reply"]
        assert reply["requestId"] == sent["requestId"]
        assert reply["fallback"] is None
        assert reply["action"]["kind"] in {a["kind"] for a in sent["legal"]}
        if reply["action"]["kind"] == "raise":
            assert 200 <= reply["action"]["amount"] <= sent["legal"][-1]["max"]


def test_adapter_rejects_missing_starting_stacks_leaks_and_forged_ledger(tmp_path):
    missing = request(20)
    del missing["startingStacks"]
    legacy_extra = request(100, 1)
    legacy_extra["startingStacks"] = [10000, 10000]
    forged = request(20)
    forged["startingStacks"] = [10000, 10000]
    leaked = request(20)
    leaked["opponentCards"] = ["Kh", "Kd"]
    results = run(tmp_path, [missing, legacy_extra, forged, leaked])
    assert all(not result["ok"] for result in results)


def test_sng_variable_blinds_and_unequal_stacks_use_actual_ledger(tmp_path):
    session = str(uuid4())
    requests = []
    for i, bb in enumerate([100, 150, 200, 400]):
        sent = request(100)
        sent.update(sessionId=session, handIndex=i * 10 + 1,
                    smallBlind=bb // 2, bigBlind=bb, startingStacks=[13000, 7000],
                    stacks=[13000 - bb, 7000 - bb // 2], bets=[bb, bb // 2], pot=bb + bb // 2,
                    legal=[{"kind": "fold"}, {"kind": "call", "amount": bb // 2},
                           {"kind": "raise", "min": 2 * bb, "max": 7000}])
        requests.append(sent)
    for sent, result in zip(requests, run(tmp_path, requests), strict=True):
        assert result["ok"], result
        assert result["reply"]["fallback"] is None, result
        action = result["reply"]["action"]
        assert action["kind"] in {a["kind"] for a in sent["legal"]}
        if action["kind"] == "raise":
            assert 2 * sent["bigBlind"] <= action["amount"] <= 7000
    bad = request(100)
    bad['smallBlind'] = 75
    assert not run(tmp_path / 'bad', [bad])[0]['ok']
