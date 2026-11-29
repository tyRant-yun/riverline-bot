"""Compile the documented original seed into explicit 169-class frequency maps."""

import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sixmax_bot.context import POSITIONS  # noqa: E402 -- standalone script bootstrap
from sixmax_bot.reference import CLASSES, SETTINGS, Reference, content_hash  # noqa: E402
from sixmax_bot import PROVIDER, __version__  # noqa: E402
from sixmax_bot.equity import DEFAULT_MODEL  # noqa: E402


def build():
    ranks = "23456789TJQKA"
    utg = {r + r for r in ranks[ranks.index("7"):]} | {"ATs", "AJs", "AQs", "AKs", "KQs", "AQo", "AKo"}
    hj = utg | {"66", "A9s", "KJs", "QJs", "JTs", "AJo"}
    co = hj | {"44", "55", "KTs", "QTs", "T9s", "98s", "KQo", "ATo"} | {"A" + r + "s" for r in "2345678"}
    btn = co | {"22", "33", "K8s", "K9s", "Q9s", "J9s", "87s", "76s", "65s",
                "KJo", "KTo", "QJo", "QTo", "JTo", "A9o"}
    opens = {"UTG": utg, "HJ": hj, "CO": co, "BTN": btn, "SB": co}
    nodes = []
    for position in POSITIONS:
        actions = ([{"kind": "check", "frequenciesByClass": dict.fromkeys(CLASSES, 1)}]
                   if position == "BB" else [
                       {"kind": "raise", "raiseToChips": 300 if position == "SB" else 250,
                        "frequenciesByClass": {c: int(c in opens[position]) for c in CLASSES}},
                       {"kind": "fold", "frequenciesByClass": {c: int(c not in opens[position])
                                                              for c in CLASSES}}])
        nodes.append({"key": "BB_OPTION" if position == "BB" else "RFI_" + position,
                      "position": position, "publicLine": "no-raise-option" if position == "BB"
                      else "all-prior-actions-fold", "actions": actions,
                      "sourceIds": ["original-design-2026-11-28"],
                      "quality": "experimental-hand-authored"})
    data = {"schema": "sixmax-reference/1", "id": PROVIDER, "version": __version__,
            "settings": SETTINGS, "sourceStatus": "experimental-hand-authored",
            "strengthVerified": False, "sourceIds": ["original-design-2026-11-28"],
            "nodes": nodes,
            "coverage": {"rfi": "six-position-explicit", "defense": "reference-checkdown-model",
                         "postflop": "reference-checkdown-model", "equity": "uniform-joint-reference",
                         "multiwayEV": "not-verified", "unknown": "explicit-safe-fallback"}}
    data["contentSha256"] = content_hash(data)
    source = {"schema": "sixmax-sources/1", "strengthVerified": False,
              "sources": [{"id": "original-design-2026-11-28", "kind": "original",
                           "author": "repository owner; implemented with Codex",
                           "locator": "docs/task-packs/sixmax-bot-2026-11-28.md",
                           "retrievedAt": "2026-11-28", "licenseStatus": "owner-controlled-not-published",
                           "redistribution": "not-granted", "verification": "engineering-only"}],
              "cardPrimitives": {"origin": "submission/hu_bot/poker.py",
                                 "sha256": hashlib.sha256((ROOT / "submission/hu_bot/poker.py").read_bytes()).hexdigest(),
                                 "functions": ["straight_high", "evaluate", "hand_class"],
                                 "licenseStatus": "owner-controlled-not-published",
                                 "excludes": ["preflop_score", "features", "HU policy and ranges"]}}
    target = ROOT / "sixmax_bot/data"
    target.mkdir(parents=True, exist_ok=True)
    model = {"schema": "sixmax-checkdown-model/1", **DEFAULT_MODEL,
             "quality": "unverified-reference-assumptions", "ranges": "uniform unknown hands",
             "foldedCards": "joint uniform latent hands, not action-conditioned bunching",
             "future": "current-price continue/fold then check-down; no further raises",
             "license": "owner-controlled-not-published", "strengthVerified": False}
    for name, content in (("reference-100bb-v1.json", data), ("source-v1.json", source),
                          ("model-v1.json", model)):
        (target / name).write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n",
                                   encoding="utf-8", newline="\n")
    Reference()
    print("Compiled six positions, 169 classes each; quality experimental-hand-authored")


if __name__ == "__main__":
    build()
