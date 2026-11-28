"""Package only the new six-player reference; never overwrite an existing artifact."""

import argparse
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from adapters.riverline_sixmax.integrity import (  # noqa: E402 -- standalone script bootstrap
    ADAPTER_FILES, FILES, digest, load_source, verify_package,
)


def refresh_source():
    here = ROOT / "adapters/riverline_sixmax"
    source = {"schema": "sixmax-package/1", "id": "sixmax-reference/0.2", "version": "0.2.0",
              "contract": "riverline-bot/2", "strategyStatus": "experimental-hand-authored",
              "strengthVerified": False,
              "files": {name: digest(ROOT / name) for name in sorted(FILES)},
              "adapterFiles": {name: digest(here / name) for name in sorted(ADAPTER_FILES)}}
    (here / "source.json").write_text(json.dumps(source, indent=2) + "\n",
                                      encoding="utf-8", newline="\n")


def build(target):
    source = load_source()
    for name, expected in source["files"].items():
        if digest(ROOT / name) != expected:
            raise ValueError("source changed; explicitly refresh the new release manifest")
    from sixmax_bot.reference import Reference
    Reference()
    if target.exists():
        verify_package(target)
        print("Verified existing sixmax package:", target)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="sixmax-stage-", dir=target.parent) as staging:
        package = Path(staging) / "package"
        package.mkdir()
        for name in source["files"]:
            destination = package / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, destination)
        (package / "manifest.json").write_text(json.dumps(source, indent=2) + "\n",
                                                encoding="utf-8", newline="\n")
        verify_package(package)
        os.replace(package, target)
    print("Verified new sixmax package:", target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh-source", action="store_true",
                        help="explicitly regenerate this new candidate's manifest; never touches HU")
    parser.add_argument("--output", type=Path, default=ROOT / "build/sixmax-core-v02")
    args = parser.parse_args()
    if args.refresh_source:
        refresh_source()
    build(args.output.resolve())
