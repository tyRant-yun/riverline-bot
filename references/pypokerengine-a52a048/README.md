# Offline public-policy reference

Pinned upstream: [ishikota/PyPokerEngine a52a048a15da276005eca4acae96fb6eeb4dc034](https://github.com/ishikota/PyPokerEngine/tree/a52a048a15da276005eca4acae96fb6eeb4dc034). Original MIT copyright/license is retained in `LICENSE.md`; `source.json` records all nine original files' SHA-256/Git blob hashes. Source files are unchanged, including historical whitespace and behavior.

Used only by `lab/sixmax/public_baselines.py` for offline comparison; nothing enters the candidate runtime/package. The adapter loads reviewed original policy/evaluator bodies, bridges the absent SDK base class with an object, wires per-decision seeded RNGs, converts card strings and the legal menu, and lets PokerKit0.7.8 settle every hand. It does not install PyPokerEngine or run a native PyPokerEngine tournament.

- Fish: original always-call policy (SDK call-zero maps to check).
- Random: original default thresholds and random legal raise amount. Equal fold/call thresholds mean the default call branch has zero probability; this historical behavior is deliberately preserved. When the disabled raise sentinel is selected, the adapter folds as upstream `ActionChecker.correct_action` does; counts are reported separately.
- Honest: original 1000 Monte Carlo samples against the original initial six-player count and original evaluator, with the original win/tie convention. It is not replaced by Treys or an improved heuristic. All sampling sees only that player's hole cards and public board.

The supplied examples are basic opponents, not independently certified strong six-player AI. See the Bot validation task pack for seeds, paired rotations, uncertainty, repairs and limitations. The modern Fullhouse Deep CFR candidate was inspected as a source candidate but not executed: its NumPy/weight and engine/serving adaptation requirements were not established in this existing environment. No result here compares against it.
