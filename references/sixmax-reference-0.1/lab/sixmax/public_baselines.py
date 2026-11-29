"""Execute pinned public example policy logic through a public-observation adapter.

Original source stays byte-for-byte intact. Only imports of the absent SDK/base
class and RNG are wired here; decision bodies and the 1000-sample Honest logic
are not rewritten. PokerKit owns settlement. This is not a PyPokerEngine match.
"""

import ast
import hashlib
import json
from pathlib import Path
import random
from time import perf_counter

from sixmax_bot.contracts import validate_request
from sixmax_bot.runtime import safe_action

REFERENCE = Path(__file__).resolve().parents[2] / "references/pypokerengine-a52a048"


def verify_sources():
    source = json.loads((REFERENCE / "source.json").read_text(encoding="utf-8"))
    for record in source["files"]:
        if hashlib.sha256((REFERENCE / record["path"]).read_bytes()).hexdigest() != record["sha256"]:
            raise ValueError("public_source_fingerprint")
    return source


def load_original(path, injected=None):
    tree = ast.parse((REFERENCE / path).read_text(encoding="utf-8"))
    # Reviewed modules contain only standard-library imports and the absent SDK.
    tree.body = [node for node in tree.body
                 if not (isinstance(node, ast.ImportFrom)
                         and node.module.startswith("pypokerengine"))
                 and not (isinstance(node, ast.Import)
                          and any(alias.name == "random" for alias in node.names))]
    namespace = {"__name__": "pinned_public_reference", "BasePokerPlayer": object,
                 **(injected or {})}
    exec(compile(tree, str(REFERENCE / path), "exec"), namespace)
    return namespace


class PublicPolicy:
    def __init__(self, name):
        verify_sources()
        if name not in ("fish", "random", "honest"):
            raise ValueError("unknown_public_policy")
        self.name = name
        self.rng = random.Random(0)
        injected = {"rand": self.rng}
        if name == "honest":
            card = load_original("pypokerengine/engine/card.py")["Card"]
            evaluator = load_original("pypokerengine/engine/hand_evaluator.py")["HandEvaluator"]
            deck = load_original("pypokerengine/engine/deck.py", {"Card": card, "random": self.rng})["Deck"]
            utility = load_original("pypokerengine/utils/card_utils.py",
                                    {"Card": card, "Deck": deck, "HandEvaluator": evaluator,
                                     "random": self.rng})
            injected.update({key: utility[key] for key in ("gen_cards", "estimate_hole_card_win_rate")})
        module = load_original(f"examples/players/{name}_player.py", injected)
        self.player = module[name.title() + "Player"]()
        self.player.receive_game_start_message({"player_num": 6})

    def decide(self, raw, seed):
        obs = validate_request(raw)
        self.rng.seed(seed)
        call = obs.menu("call")
        raise_ = obs.menu("raise")
        # Public SDK: call amount is street-total; PokerKit request call is incremental.
        actions = [{"action": "fold", "amount": 0},
                   {"action": "call", "amount": obs.bets[obs.actor] + (call.amount if call else 0)},
                   {"action": "raise", "amount": {"min": raise_.min if raise_ else -1,
                                                   "max": raise_.max if raise_ else -1}}]
        def encode(card):
            return card[1].upper() + card[0]
        started = perf_counter()
        kind, amount = self.player.declare_action(actions, [encode(c) for c in obs.own_cards],
                                                  {"community_card": [encode(c) for c in obs.board]})
        elapsed = (perf_counter() - started) * 1000
        if kind == "call" and obs.menu("check"):
            kind = "check"
        menu = obs.menu(kind)
        repair = None
        if (menu is None or (kind == "raise" and
                (type(amount) is not int or not menu.min <= amount <= menu.max))):
            # Upstream ActionChecker.correct_action converts an illegal action to fold.
            action = {"kind": "fold"} if obs.menu("fold") else safe_action(obs)
            repair = "public_output_outside_legal_menu"
        else:
            action = {"kind": kind, **({"amount": amount} if kind == "raise" else {})}
        return {"action": action, "fallback": repair, "elapsedMs": elapsed}
