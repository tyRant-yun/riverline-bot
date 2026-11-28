"""Trusted adapter bootstrap: validate every allowed package byte before importing it."""

import hashlib
import json
from pathlib import Path

PROVIDER = "sixmax-reference/0.2"
FILES = frozenset("sixmax_bot/" + name for name in (
    "__init__.py", "contracts.py", "context.py", "cards.py", "reference.py", "preflop.py",
    "postflop.py", "runtime.py", "equity.py", "data/reference-100bb-v1.json", "data/source-v1.json",
    "data/model-v1.json"))
ADAPTER_FILES = frozenset(("worker.py", "client.py", "integrity.py"))


def strict_json(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate_json_key")
            result[key] = value
        return result

    def constant(_):
        raise ValueError("nonfinite_json_number")

    return json.loads(data, object_pairs_hook=unique, parse_constant=constant)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_source():
    here = Path(__file__).resolve().parent
    source = strict_json((here / "source.json").read_bytes())
    if (source.get("schema") != "sixmax-package/1" or source.get("id") != PROVIDER
            or source.get("version") != "0.2.0" or source.get("contract") != "riverline-bot/2"
            or source.get("strengthVerified") is not False
            or source.get("strategyStatus") != "experimental-hand-authored"
            or set(source.get("files", {})) != FILES
            or set(source.get("adapterFiles", {})) != ADAPTER_FILES):
        raise ValueError("invalid_source_manifest")
    for name, expected in source["adapterFiles"].items():
        if digest(here / name) != expected:
            raise ValueError("adapter_fingerprint_mismatch")
    return source


def verify_package(package):
    package = Path(package).resolve()
    source = load_source()
    manifest = strict_json((package / "manifest.json").read_bytes())
    if manifest != source:
        raise ValueError("package_manifest_mismatch")
    # Reject extra source modules; do not allow an unexpected __init__/dependency to execute.
    entries = list(package.rglob("*"))
    if any(p.is_symlink() for p in entries):
        raise ValueError("package_symlink")
    # dont_write_bytecode does not disable reading cached bytecode. Reject caches too.
    actual = {p.relative_to(package).as_posix() for p in entries if p.is_file()}
    if actual != FILES | {"manifest.json"}:
        raise ValueError("package_file_set_mismatch")
    for name, expected in source["files"].items():
        path = package / name
        if path.is_symlink() or not path.resolve().is_relative_to(package) or digest(path) != expected:
            raise ValueError("package_fingerprint_mismatch")
    return source
