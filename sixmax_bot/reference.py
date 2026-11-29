"""Validate the complete, replaceable six-position RFI artifact."""

import hashlib
import json
import math
from pathlib import Path

from .context import POSITIONS
from .contracts import RANKS, require
from . import PROVIDER, __version__

SETTINGS = {"originPlayers": 6, "startingStackBb": 100, "sb": 50, "bb": 100,
            "ante": 0, "rake": 0}
CLASSES = tuple(a + b + suffix for i, a in enumerate(RANKS)
                for b in RANKS[:i + 1] for suffix in (("",) if a == b else ("s", "o")))


def content_hash(data):
    content = {k: v for k, v in data.items() if k != "contentSha256"}
    return hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode("utf-8")).hexdigest()


class Reference:
    def __init__(self, path=None):
        path = Path(path) if path else Path(__file__).with_name("data") / "reference-100bb-v1.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        require(data["schema"] == "sixmax-reference/1" and data["settings"] == SETTINGS,
                "reference_settings")
        require(data["id"] == PROVIDER and data["version"] == __version__
                and data["strengthVerified"] is False
                and data["sourceStatus"] == "experimental-hand-authored", "reference_quality")
        require(content_hash(data) == data["contentSha256"], "reference_hash")
        self.digest = data["contentSha256"]
        self.model = json.loads(Path(__file__).with_name("data").joinpath("model-v1.json").read_text())
        require(self.model["schema"] == "sixmax-checkdown-model/1"
                and type(self.model["samples"]) is int and 32 <= self.model["samples"] <= 256,
                "reference_model_budget")
        require(self.model["strengthVerified"] is False
                and all(type(self.model[k]) in (int, float) and math.isfinite(self.model[k])
                        and 0 <= self.model[k] <= 1
                        for k in ("cheapContinue", "expensiveContinue", "valueEquityMargin"))
                and type(self.model["sharedLooseness"]) is list
                and 1 <= len(self.model["sharedLooseness"]) <= 4
                and all(type(v) in (int, float) and math.isfinite(v) and 0 < v <= 2
                        for v in self.model["sharedLooseness"]), "reference_model_assumptions")
        self.nodes = {}
        for node in data["nodes"]:
            position = node["position"]
            require(position in POSITIONS and position not in self.nodes, "reference_position")
            kinds = {a["kind"] for a in node["actions"]}
            require(kinds == ({"check"} if position == "BB" else {"fold", "raise"}),
                    "reference_actions")
            require(len(node["actions"]) == len(kinds), "reference_actions")
            for action in node["actions"]:
                freq = action["frequenciesByClass"]
                require(set(freq) == set(CLASSES)
                        and all(type(v) in (int, float) and 0 <= v <= 1 for v in freq.values()),
                        "reference_frequencies")
                if action["kind"] == "raise":
                    require(action["raiseToChips"] == (300 if position == "SB" else 250),
                            "reference_size")
            require(all(abs(sum(a["frequenciesByClass"][c] for a in node["actions"]) - 1) < 1e-12
                        for c in CLASSES), "reference_frequency_sum")
            self.nodes[position] = node
        require(set(self.nodes) == set(POSITIONS), "reference_positions")
