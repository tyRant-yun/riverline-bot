"""Preregistered small paired-deck comparison against pinned public example policies."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import random
from statistics import mean
from time import perf_counter
from uuid import NAMESPACE_URL, uuid5

from adapters.riverline_sixmax.integrity import verify_package
from .public_baselines import PublicPolicy, REFERENCE, verify_sources
from .rules_probe import RuleOracle, fixed_deck, observation
from .solver_audit import ROOT, SPEC, write_json
from .legacy import runtime as legacy_runtime
from sixmax_bot.runtime import Runtime


def stable_seed(value):
    return int.from_bytes(hashlib.sha256(json.dumps(value, separators=(",", ":")).encode()).digest()[:8], "big")


def quantile(values, probability):
    ordered = sorted(values)
    index = (len(ordered) - 1) * probability
    lo = int(index)
    return ordered[lo] + (ordered[min(lo + 1, len(ordered) - 1)] - ordered[lo]) * (index - lo)


def paired_summary(rows, config, pool, baseline):
    lookup = {(r["seed"], r["deal"], r["heroSeat"], r["policy"]): r["payoffChips"]
              for r in rows if r["pool"] == pool}
    blocks = {}
    positions = {p: [] for p in config["heroCanonicalSeats"]}
    for seed in config["seeds"]:
        blocks[seed] = []
        for deal in range(config["dealsPerSeed"]):
            differences = []
            for seat in config["heroCanonicalSeats"]:
                delta = (lookup[seed, deal, seat, "sixmax"] - lookup[seed, deal, seat, baseline])
                # chips / 100 chips per bb * 100 hands = numerically chips in bb/100.
                differences.append(delta)
                positions[seat].append(delta)
            blocks[seed].append(mean(differences))
    rng = random.Random(config["bootstrapSeed"])
    bootstrap = []
    for _ in range(config["bootstrapReplicates"]):
        draw = []
        for seed in rng.choices(config["seeds"], k=len(config["seeds"])):
            draw.extend(rng.choices(blocks[seed], k=config["dealsPerSeed"]))
        bootstrap.append(mean(draw))
    return {"baseline": baseline, "pool": pool,
            "pairedDeltaBb100": mean([v for values in blocks.values() for v in values]),
            "exploratory95IntervalBb100": [quantile(bootstrap, .025), quantile(bootstrap, .975)],
            "seedDeltaBb100": {str(s): mean(v) for s, v in blocks.items()},
            "positionDeltaBb100": {str(p): mean(v) for p, v in positions.items()},
            "dealBlocks": sum(map(len, blocks.values())), "independentSeeds": len(blocks),
            "strengthCertified": False}


def run(output, spec_path=SPEC):
    spec = json.loads(spec_path.read_text())
    config = spec["match"]
    package = ROOT / spec.get("packagePath", "build/sixmax-core")
    source = verify_package(package)
    assert hashlib.sha256((package / "manifest.json").read_bytes()).hexdigest() == spec["candidateManifestSha256"]
    # Direct offline policy calls must be the same bytes as the pinned executable package.
    for path, digest in source["files"].items():
        assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == digest
    verify_sources()
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / "frozen-spec.json", spec)
    runtime = Runtime()
    old = legacy_runtime() if "old" in config["policies"] else None
    public = {name: PublicPolicy(name) for name in ("fish", "random", "honest")}
    oracle = RuleOracle()
    started = perf_counter()
    rows, metrics = [], {}
    try:
        for pool, opponents in config["pools"].items():
            for seed in config["seeds"]:
                for deal in range(config["dealsPerSeed"]):
                    deck = fixed_deck(seed=stable_seed(["deck", seed, deal]))
                    for hero in config["heroCanonicalSeats"]:
                        seats = [(hero + offset) % 6 for offset in range(1, 6)]
                        assignments = dict(zip(seats, opponents))
                        for policy in config["policies"]:
                            actions = []
                            state = oracle.replay(actions, deck)
                            key = json.dumps([pool, seed, deal, hero], separators=(",", ":"))
                            hand_id = str(uuid5(NAMESPACE_URL, key))
                            for _ in range(config["maxActionsPerHand"]):
                                if state["complete"]:
                                    break
                                if perf_counter() - started > config["maxRunSeconds"]:
                                    raise TimeoutError("preregistered_run_budget_exhausted")
                                actor = state["actor"]
                                name = policy if actor == hero else assignments[actor]
                                raw = observation(state, dealer=(seed + deal) % 6,
                                                  player_id=f"seat-{actor}", hand_id=hand_id)
                                raw["sessionId"] = str(uuid5(NAMESPACE_URL, pool))
                                raw["requestId"] = str(uuid5(NAMESPACE_URL, key + ":" + str(len(actions))))
                                raw["seed"] = str(stable_seed([seed, deal, hero, actor, len(actions)]))
                                if name in ("sixmax", "old"):
                                    decision = (runtime if name == "sixmax" else old).decide(raw)
                                    action, fallback, elapsed = decision.action, decision.fallback, decision.elapsed_ms
                                    assert fallback not in ("policy_error", "local_deadline"), fallback
                                else:
                                    decision = public[name].decide(raw, int(raw["seed"]))
                                    action, fallback, elapsed = (decision[k] for k in ("action", "fallback", "elapsedMs"))
                                metric = metrics.setdefault(name, {"decisions": 0, "fallbacks": Counter(),
                                                                   "over300ms": 0, "maxElapsedMs": 0})
                                metric["decisions"] += 1
                                if fallback:
                                    metric["fallbacks"][fallback] += 1
                                metric["over300ms"] += elapsed > 300
                                metric["maxElapsedMs"] = max(metric["maxElapsedMs"], elapsed)
                                legal = next((a for a in state["legal"] if a["kind"] == action["kind"]), None)
                                assert legal is not None, "illegal_final_action"
                                if action["kind"] == "raise":
                                    assert type(action["amount"]) is int and legal["min"] <= action["amount"] <= legal["max"]
                                actions.append({"actor": actor, **action})
                                state = oracle.replay(actions, deck)
                            assert state["complete"] and sum(state["stacks"]) == 60000
                            assert sum(state["payoffs"]) == 0
                            rows.append({"pool": pool, "seed": seed, "deal": deal, "heroSeat": hero,
                                         "policy": policy, "payoffChips": state["payoffs"][hero],
                                         "actions": len(actions), "deckSha256": hashlib.sha256("".join(deck).encode()).hexdigest()})
                    print(json.dumps({"pool": pool, "seed": seed, "deal": deal,
                                      "completeHands": len(rows), "elapsedSeconds": round(perf_counter() - started, 2)}), flush=True)
    except Exception as exc:
        write_json(output / "incomplete.json", {"error": type(exc).__name__, "message": str(exc),
                                                "rows": rows, "metrics": metrics,
                                                "eligibleForStrengthConclusion": False})
        raise
    finally:
        oracle.close()
    expected = len(config["pools"]) * len(config["seeds"]) * config["dealsPerSeed"] * 6 * len(config["policies"])
    assert len(rows) == expected
    summaries = [paired_summary(rows, config, pool, baseline)
                 for pool in config["pools"] for baseline in config["policies"] if baseline != "sixmax"]
    summary = {"completeHands": len(rows), "elapsedSeconds": perf_counter() - started,
               "specSha256": hashlib.sha256(spec_path.read_bytes()).hexdigest(),
               "candidateManifestSha256": spec["candidateManifestSha256"],
               "publicSourceManifestSha256": hashlib.sha256((REFERENCE / "source.json").read_bytes()).hexdigest(),
               "sourceCommit": verify_sources()["commit"], "metrics": metrics,
               "strengthCertified": False, "interpretation": "small exploratory example-opponent pilot only",
               "comparisons": summaries}
    write_json(output / "hands.json", rows)
    write_json(output / "summary.json", summary)
    print(json.dumps({"completeHands": len(rows), "comparisons": summaries}), flush=True)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--spec", type=Path, default=SPEC)
    args = parser.parse_args()
    run(args.output.resolve(), args.spec.resolve())
