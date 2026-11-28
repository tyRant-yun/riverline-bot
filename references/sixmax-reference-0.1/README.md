# Frozen S01 reference

This directory preserves the owner's original `sixmax-reference/0.1` candidate bytes before v0.2 changes. `snapshot.json` records the original paths, snapshot paths and SHA-256 hashes; `package/manifest.json` is the original 0.1 release manifest. Original package hash: `8f2ff1c520d2bfabe000708d0a17fb0eef01f25245a3a00b89181d3c38f3cacb`.

The package, its adapter/source manifest and the then-current evaluation scripts are retained. No new open-source license is granted. This is the repository owner's frozen reference, distinct from the MIT PyPokerEngine public examples in the neighbouring reference directory.

The current offline evaluator loads the original package under a separate module namespace via `lab/sixmax/legacy.py`, checks every snapshot hash and disables bytecode writes. It does not rename the new policy to simulate an old baseline. Historical evaluation scripts are retained as source evidence; their original workspace-relative paths need the original layout to run independently.
