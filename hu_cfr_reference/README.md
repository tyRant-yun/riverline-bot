# HU CFR reference 0.1

Independent research provider `hu-cfr-reference/0.1`. This adds an exact-tree 100BB
preflop overlay alongside the unchanged five-file HU v2.2.2 release. It is not
registered in the product yet and is not a complete same-source postflop/GTO Bot.

The Solver line alone produces precompiled blueprints. The pinned schema is copied
without byte changes into `contracts/hu-reference/hu-blueprint-v1.schema.json`.
The loader checks file/tree/schema hashes, full 169/1326 domains, independent root
factors, exact paths/actors/menus, finite normalized probabilities and unavailable
states. No source CFR, network, database, LLM or external Solver is read online.

Compile the two real, complete published scenarios with existing Python:

```powershell
E:/riverline-bot/.venv/Scripts/python.exe -B -m lab.hu_reference.prepare --handoff E:/poker_coach/.data/reference-candidates/hu-experience-solver-20261202/handoff.json --output E:/poker_coach/.data/reference-candidates/hu-experience-bot-20261202/UNIQUE_PACKAGE_RUN
```

`bundles.json` lists absolute local package paths and manifest SHA256 values. Default
scenario is `old-limp`; `new-no-rake` is a separate package and tree. Never combine
two 2.5BB menus. The original and compiled artifact identities remain distinct.
Directories are exclusive; a partial build never publishes `bundles.json`.
These local ignored data files do not exist automatically after a Git checkout.

Run one selected package using its manifest hash:

```powershell
E:/riverline-bot/.venv/Scripts/python.exe -B -u PACKAGE/worker.py --package PACKAGE --manifest-sha256 MANIFEST_SHA256
```

The JSONL request is the strict public `riverline-bot/2` observation. The ready frame
and replies identify the new provider, blueprint, tree and source. Replies keep
request/hand/revision/sequence, action, elapsedMs and fallback; `policy` identifies
`cfr-preflop`, `frozen-core` or `legal-safe`, and `switchPoint` records the boundary.
The independent `Client` checks identity/source/legal action, enforces the caller's
budget, kills late/bad processes and returns explicit safe fallback. It is a source
adapter, not a workaround for the product's current provider enum.

Sampling hashes seed, handId, sequence and logical public decision identity into a
53-bit uniform variate. Same decision survives retries/restarts; different seeds
mix. Private-card class chooses a probability row, not a fixed suit group. Unknown
paths never select a nearest size. Zero reach, unavailable source, non-100BB,
postflop and low budget have distinct fallback reasons; six-player requests reject.
Preflop matching checks actual starts/contributions/pot/call price and all discrete
menu actions against the authority's live legal menu. Frozen core bytes are checked
again at package loading and kept under an isolated import name.

Offline mode uses the same compiled lookup with `--query`:

- `{"op":"source-prefix","path":[...]}` returns full source independent factors
  and class probabilities. Logical path actions use BB/SB and `raiseTo`; no real
  private cards are accepted. This is explicitly not the complete Bot range.
- `{"op":"bot-ranges","observations":[{"request":PUBLIC_REQUEST_WITHOUT_OWN_CARDS,
  "action":ACTION}],"board":[]}` enumerates both actual-policy factors along the
  complete public history, integrating private random draws. Prior is uniform
  physical combos, board conflicts are removed, and joint blockers are not applied
  twice. Optional execution metadata (`origin`, `coreFallback`, `fallback`) marks
  runtime-fault observations unavailable. Otherwise normal execution is assumed.
  Source-only continuation is never substituted after frozen fallback.

Synthetic fixtures require an explicit test flag and are refused by production
loading. Only tests may use `--test-synthetic`; acceptance rejects synthetic inputs.
Final acceptance also refuses a missing/busy compute window. Its recorded latency
includes JSONL roundtrip; no implicit fallback or larger budget counts as a pass.

Product integration owner may copy `hu_cfr_reference/*.py`, the independent worker
and source metadata, and the pinned schema by exact source commit, or use the
standalone compiled package (which contains these code hashes and frozen core).
Do not copy lab/tests into a live product or silently install a blueprint as a
formal scoring source. Keep package manifest SHA, source/tree identities and the
selected scenario in hand/report metadata. The product owner must extend provider
registration and reply parsing before exposing it; this repository does not do so.

The single acceptance record is
`E:/poker_coach/docs/task-packs/hu-reference-bot-2026-12-02.md`.
