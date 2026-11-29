"""Bounded real-solver audit of synthetic, two-survivor river subgames only."""

import argparse
import hashlib
import itertools
import json
from pathlib import Path
import subprocess

from treys import Card, Evaluator

from .public_baselines import PublicPolicy
from .rules_probe import RuleOracle, fixed_deck
from sixmax_bot.runtime import Runtime

ROOT = Path(__file__).resolve().parents[2]
SPEC = Path(__file__).with_name("comparison-spec.json")


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8", newline="\n")


def hand(combo):
    return frozenset((combo[:2], combo[2:]))


def model(report):
    """Independent pair enumeration/terminal accounting, using Treys, not engine cards."""
    data = report["input"]
    hands = report["privateCards"]
    raw_weights = [{hand(c): w for c, w in side.items()} for side in data["ranges"]]
    weights = [[raw_weights[0][hand(a)] * raw_weights[1][hand(b)]
                if hand(a).isdisjoint(hand(b)) else 0 for b in hands[1]] for a in hands[0]]
    total = sum(map(sum, weights))
    weights = [[w / total for w in row] for row in weights]
    evaluator = Evaluator()
    board = [Card.new(c) for c in data["board"]]
    scores = [[evaluator.evaluate(board, [Card.new(c) for c in hand(combo)]) for combo in side]
              for side in hands]
    pot, bet = data["pot"], data["pot"] // 2
    equity = [[1 if a < b else 0 if a > b else 0.5 for b in scores[1]] for a in scores[0]]
    show = [[pot * e for e in row] for row in equity]
    called = [[(pot + 2 * bet) * e - bet for e in row] for row in equity]
    return weights, equity, show, called


def value(weights, show, called, pot, x, y):
    return sum(weights[i][j] * ((1 - x[i]) * show[i][j]
               + x[i] * ((1 - y[j]) * pot + y[j] * called[i][j]))
               for i in range(len(x)) for j in range(len(y)))


def deviations(weights, show, called, pot, x, y):
    actual = value(weights, show, called, pot, x, y)
    br_oop = max(value(weights, show, called, pot, a, y)
                 for a in itertools.product((0, 1), repeat=len(x)))
    br_ip_oop = min(value(weights, show, called, pot, x, b)
                    for b in itertools.product((0, 1), repeat=len(y)))
    return {"oopValueChips": actual, "oopDeviationChips": br_oop - actual,
            "ipDeviationChips": actual - br_ip_oop, "nashConvChips": br_oop - br_ip_oop,
            "exploitabilityBb": (br_oop - br_ip_oop) / 200}


def independent_check(report, limits):
    weights, equity, show, called = model(report)
    nodes = {tuple(n["path"]): n for n in report["nodes"]}
    assert set(nodes) == {(), (0,), (0, 0), (1,), (1, 0), (1, 1)}
    root, response = nodes[()], nodes[(1,)]
    n, m = map(len, report["privateCards"])
    x, y = root["strategy"][n:], response["strategy"][m:]
    pot = report["input"]["pot"]
    assert root["actions"] == ["Check", f"Bet({pot // 2})"]
    assert response["actions"] == ["Fold", "Call"]
    error = 0
    for node, count in ((root, n), (response, m)):
        assert all(0 <= p <= 1 for p in node["strategy"])
        assert all(abs(node["strategy"][i] + node["strategy"][count + i] - 1) < 1e-5
                   for i in range(count))
    root_q = []
    for i in range(n):
        mass = sum(weights[i])
        q = [sum(weights[i][j] * show[i][j] for j in range(m)) / mass,
             sum(weights[i][j] * ((1 - y[j]) * pot + y[j] * called[i][j])
                 for j in range(m)) / mass]
        root_q.append(q)
        for a in range(2):
            error = max(error, abs(q[a] - root["actionEv"][a * n + i]))
        exact_equity = sum(weights[i][j] * equity[i][j] for j in range(m)) / mass
        assert abs(root["equity"][0][i] - exact_equity) < 1e-6
    response_q = []
    for j in range(m):
        reach = [weights[i][j] * x[i] for i in range(n)]
        if sum(reach) <= 1e-10:
            response_q.append(None)  # zero reach is unknown, never filled with zero EV
            continue
        q = [0, sum(reach[i] * (pot - called[i][j]) for i in range(n)) / sum(reach)]
        response_q.append(q)
        for a in range(2):
            error = max(error, abs(q[a] - response["actionEv"][a * m + j]))
    quality = deviations(weights, show, called, pot, x, y)
    assert error <= limits["maxIndependentEvErrorChips"], ("action EV", error)
    assert quality["nashConvChips"] <= limits["maxIndependentNashConvChips"], quality
    assert abs(quality["nashConvChips"] - 2 * report["exploitability"]) < 0.001
    assert report["stopReason"] == "quality-target", report["stopReason"]
    return weights, show, called, root_q, response_q, quality, error


def decision_vector(policy, side, case, oracle, runtime, public):
    result = []
    for combo in case["ranges"][side]:
        other = next(c for c in case["ranges"][1 - side] if hand(c).isdisjoint(hand(combo)))
        cards = [list(hand(combo)), list(hand(other))] if side == 0 else [list(hand(other)), list(hand(combo))]
        # Fixed ordering makes all synthetic hidden cards reproducible, without sending them to policy.
        deck = fixed_deck({0: sorted(cards[0]), 1: sorted(cards[1])}, case["board"])
        actions = [{"actor": a, "kind": "fold"} for a in (2, 3, 4, 5)]
        actions += [{"actor": 0, "kind": "call"}, {"actor": 1, "kind": "check"}]
        actions += [{"actor": a, "kind": "check"} for _ in range(2) for a in (0, 1)]
        if side:
            actions.append({"actor": 0, "kind": "raise", "amount": 100})
        raw = oracle.request(actions, deck)
        assert raw["street"] == 3 and sum(raw["active"]) == 2
        decision = runtime.decide(raw) if policy == "sixmax" else public.decide(raw, 123)
        action = decision.action if policy == "sixmax" else decision["action"]
        assert action["kind"] in (("check", "raise") if side == 0 else ("fold", "call"))
        if action["kind"] == "raise":
            assert action["amount"] == 100, "off-tree action is not silently snapped"
        result.append((hand(combo), int(action["kind"] == ("raise" if side == 0 else "call"))))
    return dict(result)


def run(output, spec_path=SPEC):
    spec = json.loads(spec_path.read_text())
    config = spec["solver"]
    solver_root = ROOT.parent / "riverline-solver"
    binary = solver_root / "engines/postflop/target/release/riverline-solver.exe"
    assert hashlib.sha256(binary.read_bytes()).hexdigest() == config["binarySha256"]
    assert subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=solver_root, text=True).strip() == config["repositoryCommit"]
    output.mkdir(parents=True, exist_ok=False)
    runtime, public, oracle = Runtime(), PublicPolicy("fish"), RuleOracle()
    results = []
    try:
        for case in config["cases"]:
            source = {**case, "schemaVersion": 1, "pot": 200, "stack": 9900,
                      "sizes": [["50%", ""], ["", ""]], "limits": config["limits"], "locks": []}
            input_path, result_path = output / (case["caseId"] + ".input.json"), output / (case["caseId"] + ".output.json")
            write_json(input_path, source)
            process = subprocess.run([str(binary), "validate-river", str(input_path), str(result_path)],
                                     capture_output=True, text=True, timeout=15)
            assert process.returncode == 0, process.stderr
            report = json.loads(result_path.read_text())
            assert report["engineCommit"] == config["upstreamCommit"] and report["input"] == source
            weights, show, called, root_q, response_q, quality, error = independent_check(report, config)
            row = {"caseId": case["caseId"], "solverQuality": quality,
                   "independentActionEvMaxErrorChips": error, "iterations": report["iterations"],
                   "elapsedMs": report["elapsedMs"], "policies": {}}
            for policy in ("sixmax", "fish"):
                vectors = [decision_vector(policy, side, case, oracle, runtime, public) for side in (0, 1)]
                x, y = [[vectors[side][hand(c)] for c in report["privateCards"][side]] for side in (0, 1)]
                details = []
                for side, choices in enumerate((x, y)):
                    for index, choice in enumerate(choices):
                        q = (root_q if side == 0 else response_q)[index]
                        details.append({"side": side, "combo": report["privateCards"][side][index],
                                        "chosenIndex": choice, "actionEvChips": q,
                                        "regretBb": (max(q) - q[choice]) / 100 if q else None})
                row["policies"][policy] = {"restrictedGame": deviations(weights, show, called, 200, x, y),
                                             "nodes": details}
            results.append(row)
            print(json.dumps({"case": case["caseId"], "solver": "quality-target",
                              "maxEvErrorChips": error,
                              "sixmaxExploitabilityBb": row["policies"]["sixmax"]["restrictedGame"]["exploitabilityBb"]}), flush=True)
    finally:
        oracle.close()
    summary = {"scope": config["model"], "rangeStatus": config["rangeStatus"],
               "fullSixPlayerStrengthVerified": False,
               "specSha256": hashlib.sha256(spec_path.read_bytes()).hexdigest(),
               "binarySha256": config["binarySha256"], "results": results}
    write_json(output / "summary.json", summary)
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--spec", type=Path, default=SPEC)
    args = parser.parse_args()
    run(args.output.resolve(), args.spec.resolve())
