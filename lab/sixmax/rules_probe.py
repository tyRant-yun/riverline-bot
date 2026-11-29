"""Use the product's unchanged PokerKit process as an independent rule oracle.

No product data/store/server is opened. All requests use synthetic decks.
"""

import json
from pathlib import Path
from queue import Queue
import random
import subprocess
from threading import Thread
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
PRODUCT = ROOT.parent / "poker_coach"
DECK = tuple(r + s for r in "23456789TJQKA" for s in "cdhs")


def fixed_deck(holes=None, board=None, seed=0):
    assigned = {}
    for seat, cards in (holes or {}).items():
        assigned.update({2 * seat + n: card for n, card in enumerate(cards)})
    for index, card in zip((13, 14, 15, 17, 19), board or ()):
        assigned[index] = card
    if len(set(assigned.values())) != len(assigned):
        raise ValueError("duplicate fixture cards")
    rest = [c for c in DECK if c not in assigned.values()]
    random.Random(seed).shuffle(rest)
    remaining = iter(rest)
    return [assigned[i] if i in assigned else next(remaining) for i in range(52)]


class RuleOracle:
    def __init__(self):
        python = PRODUCT / ".venv-rules/Scripts/python.exe"
        if not python.exists():
            raise RuntimeError("Existing product PokerKit environment required; no auto-install")
        self.child = subprocess.Popen([str(python), "-B", "-u", "engines/rules/helper.py"],
                                      cwd=PRODUCT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL,
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.frames = Queue()
        Thread(target=self._read, args=(self.child.stdout, self.frames), daemon=True).start()
        self.sequence = 0

    @staticmethod
    def _read(stream, frames):
        try:
            while line := stream.readline(131074):
                frames.put(json.loads(line))
        except Exception as exc:
            frames.put(exc)

    def replay(self, actions=(), deck=None, stacks=None):
        self.sequence += 1
        payload = {"players": 6, "deck": deck or fixed_deck(), "actions": list(actions)}
        if stacks is not None:
            payload["stacks"] = stacks
        self.child.stdin.write(json.dumps({"id": self.sequence, "input": payload}).encode() + b"\n")
        self.child.stdin.flush()
        frame = self.frames.get(timeout=10)
        if not isinstance(frame, dict) or frame.get("id") != self.sequence or not frame.get("ok"):
            raise AssertionError(frame)
        return frame["result"]

    def request(self, actions=(), deck=None, dealer=5, player_id="synthetic-player"):
        state = self.replay(actions, deck)
        if state["complete"]:
            raise ValueError("terminal fixture has no actor")
        return observation(state, dealer, player_id)

    def close(self):
        self.child.terminate()
        self.child.wait(timeout=3)
        self.child.stdin.close()
        self.child.stdout.close()


def observation(state, dealer=5, player_id="synthetic-player", hand_id=None):
    def physical(rule):
        return (dealer - 5 + rule + 6) % 6

    def mapped(values):
        result = [None] * 6
        for r, value in enumerate(values):
            result[physical(r)] = value
        return result

    return {"contract": "riverline-bot/2", "requestId": str(uuid4()),
            "handId": hand_id or str(uuid4()), "sessionId": str(uuid4()), "revision": 0,
            "sequence": len(state["events"]), "playerId": player_id, "originPlayers": 6,
            "actor": physical(state["actor"]), "dealerSeat": dealer, "street": state["street"],
            "ownCards": state["holes"][state["actor"]], "board": state["board"],
            "stacks": mapped(state["stacks"]), "startingStacks": [10000] * 6,
            "bets": mapped(state["bets"]), "active": mapped(state["active"]), "pot": state["pot"],
            "smallBlind": 50, "bigBlind": 100, "handIndex": 1,
            "history": [{**e, "actor": physical(e["actor"])} for e in state["events"]],
            "legal": state["legal"], "seed": "synthetic-acceptance", "budgetMs": 300}


def passive_to_street(oracle, street, deck):
    actions = []
    state = oracle.replay(actions, deck)
    while not state["complete"] and state["street"] < street:
        legal = next(a for a in state["legal"] if a["kind"] in ("check", "call"))
        actions.append({"actor": state["actor"], "kind": legal["kind"]})
        state = oracle.replay(actions, deck)
    return actions, state
