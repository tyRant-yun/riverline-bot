"""The acceptance report must fail unfavourable frozen comparisons, not just print means."""

import hashlib
import json

import pytest

from lab.sixmax import analyze_baseline as audit
from lab.sixmax.match_audit import paired_summary


@pytest.mark.parametrize("new_payoff,expected", [(100, True), (-100, False)])
def test_frozen_baseline_gates_respect_positive_and_negative_evidence(tmp_path, monkeypatch, new_payoff, expected):
    monkeypatch.setattr(audit, "ROOT", tmp_path)
    config = {"seeds": [1, 2], "dealsPerSeed": 1, "heroCanonicalSeats": list(range(6)),
              "policies": ["sixmax", "old", "fish", "honest"],
              "pools": {"mixed": [], "aggressive": [], "passive": []},
              "bootstrapSeed": 123, "bootstrapReplicates": 50}
    spec = {"candidate": "test", "candidateManifestSha256": "fixture", "match": config,
            "acceptance": {"passiveBaselineNoninferiorityMarginBb100": 25,
                           "localExploitabilityVersusFishMarginBb": .02,
                           "oldAggregate95LowerMustExceed": 0}}
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(json.dumps(spec))
    digest = hashlib.sha256(spec_path.read_bytes()).hexdigest()
    rows = [{"pool": pool, "seed": seed, "deal": 0, "heroSeat": seat, "policy": policy,
             "payoffChips": new_payoff if policy == "sixmax" else 0}
            for pool in config["pools"] for seed in config["seeds"]
            for seat in range(6) for policy in config["policies"]]
    comparisons = [paired_summary(rows, config, pool, baseline)
                   for pool in config["pools"] for baseline in ("old", "fish", "honest")]
    match_path, solver_path = tmp_path / "match", tmp_path / "solver"
    match_path.mkdir()
    solver_path.mkdir()
    metrics = {"sixmax": {"fallbacks": {}, "over300ms": 0}}
    (match_path / "summary.json").write_text(json.dumps({"specSha256": digest,
        "comparisons": comparisons, "metrics": metrics, "completeHands": len(rows), "elapsedSeconds": 1}))
    (match_path / "hands.json").write_text(json.dumps(rows))
    (solver_path / "summary.json").write_text(json.dumps({"specSha256": digest, "results": [{"policies": {
        "sixmax": {"restrictedGame": {"exploitabilityBb": .25}},
        "fish": {"restrictedGame": {"exploitabilityBb": .25}}}}]}))
    result = audit.analyze(spec_path, match_path, solver_path, tmp_path / "report.json")
    assert result["fixedBaselineGatePassed"] is expected
    assert result["gates"]["aggregateImprovementOverOld"] is expected
    assert result["aggregateVersusOld"]["pairedDeltaBb100"] == new_payoff
    assert result["overallPokerStrengthCertified"] is False
