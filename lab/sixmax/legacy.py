"""Load the exact frozen S01 package under an isolated module name, without bytecode."""

import hashlib
import importlib.util
import json
from pathlib import Path
import sys


def runtime():
    root = Path(__file__).resolve().parents[2] / "references/sixmax-reference-0.1"
    snapshot = json.loads((root / "snapshot.json").read_text())
    for record in snapshot["records"]:
        assert hashlib.sha256((root / record["snapshotPath"]).read_bytes()).hexdigest() == record["sha256"]
    namespace = "_sixmax_reference_v01"
    if namespace not in sys.modules:
        package = root / "package/sixmax_bot"
        spec = importlib.util.spec_from_file_location(namespace, package / "__init__.py",
                                                       submodule_search_locations=[str(package)])
        module = importlib.util.module_from_spec(spec)
        previous = sys.dont_write_bytecode
        sys.dont_write_bytecode = True
        try:
            sys.modules[namespace] = module
            spec.loader.exec_module(module)
            importlib.import_module(namespace + ".runtime")
        finally:
            sys.dont_write_bytecode = previous
    return sys.modules[namespace + ".runtime"].Runtime()
