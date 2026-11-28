"""Apply frozen baseline gates; pool aggregation retains correlated deal/seat blocks."""

import argparse
import hashlib
import json
from pathlib import Path
from statistics import mean

from .match_audit import paired_summary
from .solver_audit import ROOT, write_json


def analyze(spec_path, match_path, solver_path, output):
    spec = json.loads(spec_path.read_text())
    match = json.loads((match_path / "summary.json").read_text())
    rows = json.loads((match_path / "hands.json").read_text())
    solver = json.loads((solver_path / "summary.json").read_text())
    digest = hashlib.sha256(spec_path.read_bytes()).hexdigest()
    assert match["specSha256"] == solver["specSha256"] == digest
    config = spec["match"]
    pools = list(config["pools"])
    pooled = []
    for seed in config["seeds"]:
        for deal in range(config["dealsPerSeed"]):
            for seat in config["heroCanonicalSeats"]:
                for policy in config["policies"]:
                    selected = [r for r in rows if r["seed"] == seed and r["deal"] == deal
                                and r["heroSeat"] == seat and r["policy"] == policy]
                    assert len(selected) == len(pools) and {r["pool"] for r in selected} == set(pools)
                    pooled.append({"pool": "all-pools-paired", "seed": seed, "deal": deal,
                                   "heroSeat": seat, "policy": policy,
                                   "payoffChips": mean(r["payoffChips"] for r in selected)})
    aggregate = paired_summary(pooled, config, "all-pools-paired", "old")
    margin = spec["acceptance"]["passiveBaselineNoninferiorityMarginBb100"]
    ordinary = [row for row in match["comparisons"] if row["pool"] == "passive"
                and row["baseline"] in ("fish", "honest")]
    gates = {"solverVersusFish": all(
        c["policies"]["sixmax"]["restrictedGame"]["exploitabilityBb"] <=
        c["policies"]["fish"]["restrictedGame"]["exploitabilityBb"] +
        spec["acceptance"]["localExploitabilityVersusFishMarginBb"] for c in solver["results"]),
        "aggregateImprovementOverOld": aggregate["exploratory95IntervalBb100"][0] >
        spec["acceptance"]["oldAggregate95LowerMustExceed"],
        "passiveFishNoninferiority": next(r for r in ordinary if r["baseline"] == "fish")["exploratory95IntervalBb100"][0] >= -margin,
        "passiveHonestNoninferiority": next(r for r in ordinary if r["baseline"] == "honest")["exploratory95IntervalBb100"][0] >= -margin,
        "noCandidatePolicyFailure": not any(
            k in ("policy_error", "local_deadline") or k.startswith("unsupported")
            for k in match["metrics"]["sixmax"]["fallbacks"]),
        "candidateUnder300ms": match["metrics"]["sixmax"]["over300ms"] == 0}
    result = {"candidate": spec["candidate"], "candidateManifestSha256": spec["candidateManifestSha256"],
              "specSha256": digest, "gates": gates, "fixedBaselineGatePassed": all(gates.values()),
              "overallPokerStrengthCertified": False, "aggregateVersusOld": aggregate,
              "passiveBaselines": ordinary, "allComparisons": match["comparisons"],
              "metrics": match["metrics"], "completeHands": match["completeHands"],
              "elapsedSeconds": match["elapsedSeconds"], "solverResults": solver["results"],
              "artifacts": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                            for p in (match_path / "summary.json", match_path / "hands.json", solver_path / "summary.json")}}
    write_json(output, result)
    print(json.dumps({"gates": gates, "aggregateVersusOld": aggregate, "passiveBaselines": ordinary}, indent=2))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--match", type=Path, required=True)
    parser.add_argument("--solver", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    analyze(args.spec.resolve(), args.match.resolve(), args.solver.resolve(), args.output.resolve())
