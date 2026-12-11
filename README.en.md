# Riverline HU Bot

[简体中文](README.md) · [Status](docs/STATUS.md) · [Documentation](docs/README.md)

Riverline Bot contains the independent practice-opponent runtime, offline evaluation and product adapters for Riverline. It chooses actions from its own cards and public game events. It is **not** a postflop solver and does not claim GTO play. The [Windows workbench](https://github.com/tyRant-yun/riverline-releases) and [CFR/DCFR solver research](https://github.com/tyRant-yun/riverline-solver) live in separate repositories.

| Area | Evidence and limits |
| --- | --- |
| `submission/hu_bot/v2_*` | Frozen five-file HU policy core v2.2.2 final-r9, pinned by [file hashes](provenance/baseline.json). |
| `adapters/riverline` | Bounded JSONL adapter for product integration. The local worker does not connect to a competition platform. |
| `sixmax_bot` and `adapters/riverline_sixmax` | Separate 100 BB six-max reference `sixmax-reference/0.2`, with a [limited baseline check](docs/task-packs/sixmax-baseline-v02-2026-11-28.md), not a certification of playing strength or a feature of the Windows HU preview. |
| `policy_core`, `lab`, `tests` and `tools` | Policy-component development, offline experiments and regression tests. See [status](docs/STATUS.md) to distinguish verified behavior from work in progress. |

## Run checks from the repository root

```powershell
py -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-dev.txt
.venv/Scripts/python.exe -m pytest -q --import-mode=importlib
.venv/Scripts/python.exe scripts/package-core.py
.venv/Scripts/python.exe adapters/riverline/worker.py build/core
```

The last command starts a local worker that waits for JSONL input. Policy changes require a new version, new fingerprints and product integration checks. The six-max reference [uses its own package](docs/task-packs/sixmax-bot-2026-11-28.md) and does not replace the HU core.

See the [development queue](docs/DEVELOPMENT.md), [historical baselines](docs/archive/README.md), [research records](reports/README.md) and [third-party notices](THIRD_PARTY_NOTICES.md). Repository visibility is not an open-source license for the original policy.
