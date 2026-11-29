"""Offline-only posterior over unknown cards, using the exact installed policy bytes.

One JSON request produces one JSON result and exits.  This is deterministic policy
replay, not a Solver range or a best response to the Bot's continuation strategy.
The CLI's supervising process bounds the *whole* replay, including package loads.
"""

import argparse
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import importlib
import importlib.util
from importlib.metadata import version
from itertools import combinations
import json
import math
from pathlib import Path
import subprocess
import sys
from time import perf_counter
from types import SimpleNamespace
from uuid import UUID


HU_PROVIDER = "hu-v2.2.2-experimental"
SIXMAX_PROVIDER = "sixmax-reference/0.2"
DECK = tuple(r + s for r in "23456789TJQKA" for s in "cdhs")
CARD_SET = frozenset(DECK)
PHASES = ("preflop", "flop", "turn", "river")
REQUEST_FIELDS = frozenset("""contract requestId handId sessionId revision sequence playerId
originPlayers actor dealerSeat street ownCards board stacks startingStacks bets active pot
smallBlind bigBlind handIndex history legal seed budgetMs""".split())
HU_FILES = frozenset("hu_bot/" + n for n in (
    "__init__.py", "poker.py", "v2_contracts.py", "v2_policy.py", "v2_runtime.py"))
SIXMAX_FILES = frozenset("sixmax_bot/" + n for n in (
    "__init__.py", "cards.py", "context.py", "contracts.py", "equity.py", "postflop.py",
    "preflop.py", "reference.py", "runtime.py", "data/model-v1.json",
    "data/reference-100bb-v1.json", "data/source-v1.json"))
MAX_FRAME_BYTES = 8 * 1024 * 1024


class Unavailable(ValueError):
    """A complete, trustworthy posterior cannot be returned."""


def require(condition, reason):
    if not condition:
        raise Unavailable(reason)


def strict_json(data):
    def unique(pairs):
        value = {}
        for key, item in pairs:
            require(key not in value, "duplicate_json_key")
            value[key] = item
        return value

    def nonfinite(_):
        raise Unavailable("nonfinite_json_number")

    return json.loads(data, object_pairs_hook=unique, parse_constant=nonfinite)


def integer(value, low=0, high=1_000_000):
    return type(value) is int and low <= value <= high


def cards(value, reason):
    require(type(value) is list and all(type(c) is str and c in CARD_SET for c in value),
            reason)
    require(len(set(value)) == len(value), reason)
    return value


def check_deadline(deadline):
    if perf_counter() >= deadline:
        raise Unavailable("deadline_exceeded")


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True).encode("utf-8")).hexdigest()


def source_path(provider):
    here = Path(__file__).resolve().parent
    if provider == HU_PROVIDER:
        return here / "source.json"
    # Canonical Bot source layout and the product's pinned snapshot layout.
    candidates = (here.parent / "riverline_sixmax" / "source.json",
                  here.parent / "bot-sixmax" / "source.json")
    return next((p for p in candidates if p.is_file()), candidates[0])


def verify_package(package, provider):
    require(package is not None, "package_directory_required")
    package = Path(package)
    require(not package.is_symlink(), "package_symlink")
    package = package.resolve()
    source_file = source_path(provider)
    try:
        source = strict_json(source_file.read_bytes())
        manifest = strict_json((package / "manifest.json").read_bytes())
    except OSError as exc:
        raise Unavailable("package_or_source_missing") from exc
    expected_files = HU_FILES if provider == HU_PROVIDER else SIXMAX_FILES
    require(type(source) is dict and source.get("id") == provider
            and source.get("strengthVerified") is False
            and type(source.get("files")) is dict and set(source["files"]) == expected_files,
            "source_manifest_mismatch")
    if provider == HU_PROVIDER:
        require(source.get("version") == "2.2.2-final-r9"
                and source.get("contract") == "riverline-bot/1"
                and source.get("strategyStatus") == "experimental-model-limited"
                and type(source.get("sourceArchiveSha256")) is str
                and len(source["sourceArchiveSha256"]) == 64, "source_version_mismatch")
    else:
        require(source.get("schema") == "sixmax-package/1"
                and source.get("version") == "0.2.0"
                and source.get("contract") == "riverline-bot/2"
                and source.get("strategyStatus") == "experimental-hand-authored"
                and type(source.get("adapterFiles")) is dict
                and set(source["adapterFiles"]) == {"worker.py", "client.py", "integrity.py"},
                "source_version_mismatch")
        for name, expected in source["adapterFiles"].items():
            require(hashlib.sha256(source_file.with_name(name).read_bytes()).hexdigest()
                    == expected, "adapter_fingerprint_mismatch")
    require(manifest == source, "package_manifest_mismatch")
    entries = list(package.rglob("*"))
    require(not any(p.is_symlink() for p in entries), "package_symlink")
    actual = {p.relative_to(package).as_posix() for p in entries if p.is_file()}
    require(actual == expected_files | {"manifest.json"}, "package_file_set_mismatch")
    for name, expected in source["files"].items():
        path = package / name
        require(path.resolve().is_relative_to(package)
                and hashlib.sha256(path.read_bytes()).hexdigest() == expected,
                "package_fingerprint_mismatch")
    return package, source


@contextmanager
def policy_modules(package, source):
    """Load the verified package under an isolated name, never an existing import."""
    name = "hu_bot" if source["id"] == HU_PROVIDER else "sixmax_bot"
    alias = "_riverline_review_" + name + "_" + canonical_hash(str(package))[:16]
    previous_bytecode = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec = importlib.util.spec_from_file_location(
            alias, package / name / "__init__.py",
            submodule_search_locations=[str(package / name)])
        module = importlib.util.module_from_spec(spec)
        sys.modules[alias] = module
        spec.loader.exec_module(module)
        require(module.__version__ == ("2.2.2" if name == "hu_bot" else "0.2.0"),
                "runtime_version_mismatch")
        if name == "hu_bot":
            require(version("chipzen-bot") == "0.4.0", "policy_dependency_version_mismatch")
            yield (importlib.import_module(alias + ".v2_contracts"),
                   importlib.import_module(alias + ".v2_policy"))
        else:
            require(module.PROVIDER == SIXMAX_PROVIDER, "runtime_version_mismatch")
            runtime = importlib.import_module(alias + ".runtime")
            # Reference and model are loaded from this verified package, unmodified.
            yield runtime
    finally:
        sys.dont_write_bytecode = previous_bytecode
        for key in list(sys.modules):
            if key == alias or key.startswith(alias + "."):
                del sys.modules[key]


def prepare_request(raw, own_cards, provider):
    require(type(raw) is dict, "invalid_request")
    request = deepcopy(raw)
    # The product intentionally omits this field.  Never inspect a supplied real hand.
    request["ownCards"] = list(own_cards)
    require(request.keys() == REQUEST_FIELDS, "strict_request_fields")
    require(request["contract"] == "riverline-bot/2", "unsupported_request_contract")
    count = 2 if provider == HU_PROVIDER else 6
    for name in ("requestId", "handId", "sessionId"):
        value = request[name]
        require(type(value) is str and len(value) == 36, "invalid_identity")
        try:
            require(str(UUID(value)) == value, "invalid_identity")
        except (ValueError, AttributeError) as exc:
            raise Unavailable("invalid_identity") from exc
    for name, limit in (("playerId", 100), ("seed", 128)):
        require(type(request[name]) is str and 1 <= len(request[name]) <= limit,
                "invalid_identity")
    for name in ("revision", "sequence", "actor", "dealerSeat", "street", "pot",
                 "handIndex", "budgetMs", "smallBlind", "bigBlind", "originPlayers"):
        require(integer(request[name]), "invalid_integer")
    require(request["originPlayers"] == count, "provider_table_mismatch")
    require(request["actor"] < count and request["dealerSeat"] < count
            and request["street"] < 4, "invalid_seat_or_street")
    require(request["smallBlind"] == 50 and request["bigBlind"] == 100,
            "unsupported_blinds")
    require(request["handIndex"] >= 1 and 1 <= request["budgetMs"] <= 1000,
            "invalid_budget")
    board = cards(request["board"], "invalid_board")
    require(len(board) == (0, 3, 4, 5)[request["street"]]
            and len(set(board + list(own_cards))) == len(board) + 2, "invalid_visible_cards")
    for name in ("stacks", "startingStacks", "bets"):
        require(type(request[name]) is list and len(request[name]) == count
                and all(integer(v) for v in request[name]), "invalid_amount_array")
    require(all(v > 0 for v in request["startingStacks"])
            and sum(request["startingStacks"]) == sum(request["stacks"]) + request["pot"],
            "starting_stack_ledger_conflict")
    require(type(request["active"]) is list and len(request["active"]) == count
            and all(type(v) is bool for v in request["active"]), "invalid_active")
    actor = request["actor"]
    require(request["active"][actor] and request["stacks"][actor] > 0
            and sum(request["active"]) >= 2, "inactive_actor")
    history = request["history"]
    require(type(history) is list and len(history) <= 300
            and request["sequence"] == len(history), "invalid_sequence")
    previous_street = 0
    for event in history:
        require(type(event) is dict and {"actor", "kind", "street"} <= event.keys()
                and event.keys() <= {"actor", "kind", "street", "amount"}, "invalid_history")
        require(integer(event["actor"], 0, count - 1)
                and integer(event["street"], previous_street, request["street"])
                and type(event["kind"]) is str
                and event["kind"] in ("fold", "check", "call", "raise"), "invalid_history")
        require("amount" not in event or integer(event["amount"]), "invalid_history_amount")
        require(event["kind"] != "raise" or "amount" in event, "missing_raise_to")
        previous_street = event["street"]
    legal = request["legal"]
    require(type(legal) is list and 1 <= len(legal) <= 4, "invalid_legal")
    for action in legal:
        require(type(action) is dict and "kind" in action
                and action.keys() <= {"kind", "amount", "min", "max"}
                and type(action["kind"]) is str
                and action["kind"] in ("fold", "check", "call", "raise"), "invalid_legal")
        require(all(integer(v) for k, v in action.items() if k != "kind"),
                "invalid_legal_amount")
        if action["kind"] == "raise":
            require(action.keys() == {"kind", "min", "max"}
                    and action["min"] <= action["max"], "invalid_raise_bounds")
        else:
            require(action.keys() <= {"kind", "amount"}
                    and (action["kind"] != "call" or "amount" in action),
                    "invalid_legal_bounds")
    require(len({a["kind"] for a in legal}) == len(legal), "duplicate_legal_action")
    return request


def hu_raw(request):
    """Keep the live worker's SDK mapping, including public blinds and starts."""
    history = [{"phase": "preflop", "seat": request["dealerSeat"],
                "action": "post_small_blind", "amount": 50},
               {"phase": "preflop", "seat": 1 - request["dealerSeat"],
                "action": "post_big_blind", "amount": 100}]
    history += [{"phase": PHASES[e["street"]], "seat": e["actor"], "action": e["kind"],
                 "amount": e.get("amount", 0)} for e in request["history"]]
    actor = request["actor"]
    call = next((a for a in request["legal"] if a["kind"] == "call"), None)
    raise_ = next((a for a in request["legal"] if a["kind"] == "raise"), None)
    return SimpleNamespace(
        action_history=history, phase=PHASES[request["street"]], your_seat=actor,
        dealer_seat=request["dealerSeat"], hand_number=request["handIndex"],
        round_id=request["handId"], hole_cards=request["ownCards"], board=request["board"],
        pot=request["pot"], your_stack=request["stacks"][actor],
        opponent_stacks=[request["stacks"][1 - actor]],
        to_call=call.get("amount", 0) if call else 0,
        min_raise=raise_["min"] if raise_ else 0, max_raise=raise_["max"] if raise_ else 0,
        valid_actions=[a["kind"] for a in request["legal"]])


def hu_action(modules, request, _deadline):
    contracts, policy = modules
    snapshot = contracts.capture(hu_raw(request), request["bigBlind"], request["startingStacks"])
    decision, _ = policy.choose(snapshot)
    action, fallback = policy.legalize(snapshot, decision)
    require(action.action in snapshot.valid_actions, "post_legalize_validation")
    action = action.to_dict()
    kind = action["action"]
    if kind == "all_in":
        kind = "raise"
        action["amount"] = next(a["max"] for a in request["legal"] if a["kind"] == "raise")
    return {"kind": kind, **({"amount": action["amount"]} if kind == "raise" else {})}, fallback


def sixmax_action(runtime, reference, request, deadline):
    obs = runtime.validate_request(request)
    ctx = runtime.capture(obs)
    # No per-turn deadline and no reduced sample model: all candidates use the same
    # complete reference.  The sole deadline is the offline request's global bound.
    intent = (runtime.choose_postflop(ctx, reference.model, deadline) if obs.street
              else runtime.choose_preflop(ctx, reference, deadline))
    return runtime.legalize(obs, intent)


def validate_action(action, request):
    require(type(action) is dict and type(action.get("kind")) is str
            and action["kind"] in ("fold", "check", "call", "raise"), "invalid_observed_action")
    expected = {"kind", "amount"} if action["kind"] == "raise" else {"kind"}
    require(action.keys() == expected, "invalid_observed_action")
    menu = next((a for a in request["legal"] if a["kind"] == action["kind"]), None)
    require(menu is not None, "observed_action_not_legal")
    if action["kind"] == "raise":
        require(integer(action["amount"]) and menu["min"] <= action["amount"] <= menu["max"],
                "observed_action_not_legal")


def observations(raw, provider, own_cards):
    require(type(raw) is list and len(raw) <= 300, "invalid_observations")
    result = []
    previous = None
    for row in raw:
        require(type(row) is dict and {"request", "action", "executed"} <= row.keys()
                and row.keys() <= {"request", "action", "executed", "fallback"},
                "invalid_observation")
        require(row["executed"] == provider, "executed_provider_mismatch")
        fallback = row.get("fallback")
        require(fallback is None or (provider == SIXMAX_PROVIDER and fallback == "size_capped"),
                "historical_fallback")
        request = prepare_request(row["request"], own_cards, provider)
        validate_action(row["action"], request)
        if previous:
            prior, prior_action, _ = previous
            require(all(request[k] == prior[k] for k in (
                "handId", "sessionId", "playerId", "actor", "dealerSeat", "handIndex",
                "startingStacks")), "observation_identity_changed")
            require(request["sequence"] > prior["sequence"]
                    and request["street"] >= prior["street"]
                    and request["board"][:len(prior["board"])] == prior["board"]
                    and request["history"][:len(prior["history"])] == prior["history"],
                    "observation_prefix_changed")
            event = request["history"][prior["sequence"]]
            require(event["actor"] == prior["actor"] and event["street"] == prior["street"]
                    and event["kind"] == prior_action["kind"]
                    and (event["kind"] != "raise"
                         or event.get("amount") == prior_action["amount"]),
                    "observed_action_missing_from_prefix")
        previous = (request, dict(row["action"]), fallback)
        result.append(previous)
    return result


def unavailable(provider, reason):
    return {"status": "unavailable", "provider": provider, "reason": reason}


def budget_seconds(payload):
    value = payload.get("maxSeconds", 30) if type(payload) is dict else 30
    require(type(value) in (int, float) and math.isfinite(value) and 0 < value <= 30,
            "invalid_max_seconds")
    return float(value)


def replay(payload, hu_package=None, sixmax_package=None):
    """Return a complete 0/1 posterior or unavailable; never publish partial weights."""
    provider = payload.get("provider") if type(payload) is dict else None
    try:
        deadline = perf_counter() + budget_seconds(payload)
        require(type(payload) is dict and {"provider", "deadCards", "observations"} <= payload.keys()
                and payload.keys() <= {"provider", "deadCards", "observations", "maxSeconds"},
                "invalid_review_request")
        require(provider in (HU_PROVIDER, SIXMAX_PROVIDER), "unsupported_provider")
        current_board = cards(payload["deadCards"], "invalid_dead_cards")
        require(len(current_board) in (0, 3, 4, 5), "invalid_dead_cards")
        dead = set(current_board)
        raw_rows = payload["observations"]
        require(type(raw_rows) is list and len(raw_rows) <= 300, "invalid_observations")
        # deadCards is the complete ordered public board at the review cursor.
        # Every historical observation must be a prefix of that same board.
        for row in raw_rows:
            require(type(row) is dict and type(row.get("request")) is dict, "invalid_observation")
            board = cards(row["request"].get("board"), "invalid_board")
            require(board == current_board[:len(board)], "observation_board_not_current_prefix")
        # A validation placeholder is disjoint from every historical board. It
        # never restricts the prior or reaches a policy call as a real hand.
        placeholder = tuple(c for c in DECK if c not in dead)[:2]
        rows = observations(raw_rows, provider, placeholder)
        check_deadline(deadline)
        package, source = verify_package(
            hu_package if provider == HU_PROVIDER else sixmax_package, provider)
        check_deadline(deadline)
        steps = []
        candidates = list(combinations(DECK, 2))
        snapshots = [{"kind": "prior", "street": 0, "board": [],
                      "combos": ["".join(c) for c in candidates]}]
        visible_board = []

        def public_count(combos):
            # Preserve the existing steps' final-board-conditioned counts, while
            # snapshots retain hands containing cards not yet revealed then.
            return sum(not (dead & set(combo)) for combo in combos)

        def reveal(board, sequence=None):
            nonlocal candidates, visible_board
            check_deadline(deadline)
            newly_visible = set(board[len(visible_board):])
            candidates = [c for c in candidates if not (newly_visible & set(c))]
            require(bool(candidates), "zero_reach")
            visible_board = list(board)
            snapshots.append({"kind": "board", "street": (0, 3, 4, 5).index(len(board)),
                              "board": list(board), "combos": ["".join(c) for c in candidates],
                              **({"sequence": sequence} if sequence is not None else {})})

        if rows:
            with policy_modules(package, source) as modules:
                reference = modules.Reference() if provider == SIXMAX_PROVIDER else None
                for request, observed, fallback in rows:
                    if request["board"] != visible_board:
                        reveal(request["board"], request["sequence"])
                    before = public_count(candidates)
                    retained = []
                    for combo in candidates:
                        check_deadline(deadline)
                        # Copy only the historical request; no deadCards or future
                        # board are fed to either policy, capture, or policy RNG.
                        request["ownCards"] = list(combo)
                        if provider == HU_PROVIDER:
                            actual, actual_fallback = hu_action(modules, request, deadline)
                        else:
                            actual, actual_fallback = sixmax_action(
                                modules, reference, request, deadline)
                        check_deadline(deadline)
                        if actual == observed and actual_fallback == fallback:
                            retained.append(combo)
                    candidates = retained
                    require(bool(candidates), "zero_reach")
                    steps.append({"sequence": request["sequence"], "street": request["street"],
                                  "candidateCountBefore": before,
                                  "candidateCount": public_count(candidates)})
                    snapshots.append({"kind": "action", "sequence": request["sequence"],
                                      "street": request["street"], "board": list(visible_board),
                                      "combos": ["".join(c) for c in candidates]})
        reveal(current_board)
        check_deadline(deadline)
        return {"status": "available", "weights": {"".join(c): 1 for c in candidates},
                "candidateCount": len(candidates), "steps": steps, "snapshots": snapshots,
                "provider": provider,
                "sourceHash": canonical_hash(source),
                "method": "deterministic-policy-replay" if rows else "uniform-prior-no-own-actions"}
    except Unavailable as exc:
        return unavailable(provider, str(exc))
    except TimeoutError:
        return unavailable(provider, "deadline_exceeded")
    except ImportError:
        return unavailable(provider, "policy_dependency_unavailable")
    except Exception:
        return unavailable(provider, "policy_replay_failed")


def run_bounded(payload, hu_package=None, sixmax_package=None):
    """Process isolation also bounds a policy call that stops checking deadlines."""
    provider = payload.get("provider") if type(payload) is dict else None
    process = None
    try:
        seconds = budget_seconds(payload)
        started = perf_counter()
        frame = json.dumps(payload, allow_nan=False).encode("utf-8")
        command = [sys.executable, "-B", str(Path(__file__).resolve()), "--replay-child"]
        if hu_package is not None:
            command += ["--hu-package", str(hu_package)]
        if sixmax_package is not None:
            command += ["--sixmax-package", str(sixmax_package)]
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            stdout, _ = process.communicate(
                frame,
                timeout=max(.001, seconds - (perf_counter() - started)))
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            return unavailable(provider, "deadline_exceeded")
        if perf_counter() - started >= seconds:
            return unavailable(provider, "deadline_exceeded")
        require(process.returncode == 0, "replay_process_failed")
        result = strict_json(stdout)
        require(type(result) is dict and result.get("status") in ("available", "unavailable")
                and result.get("provider") == provider, "invalid_replay_result")
        return result
    except Unavailable as exc:
        return unavailable(provider, str(exc))
    except Exception:
        return unavailable(provider, "replay_process_failed")
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            process.communicate()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hu-package", type=Path)
    parser.add_argument("--sixmax-package", type=Path)
    parser.add_argument("--replay-child", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    provider = None
    try:
        frame = sys.stdin.buffer.readline(MAX_FRAME_BYTES + 1)
        require(len(frame) <= MAX_FRAME_BYTES, "request_frame_limit")
        payload = strict_json(frame)
        provider = payload.get("provider") if type(payload) is dict else None
        result = (replay if args.replay_child else run_bounded)(
            payload, args.hu_package, args.sixmax_package)
    except Unavailable as exc:
        result = unavailable(provider, str(exc))
    except Exception:
        result = unavailable(provider, "invalid_json_request")
    print(json.dumps(result, allow_nan=False, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    main()
