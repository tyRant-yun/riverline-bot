"""Actual process/package/whole-hand acceptance. Synthetic engineering evidence only."""

from copy import deepcopy
import ast
from collections import Counter
import json
from pathlib import Path
import shutil
import subprocess
import sys
from time import perf_counter
from uuid import uuid4

import pytest

from adapters.riverline_sixmax.client import Client
from adapters.riverline_sixmax.integrity import PROVIDER, strict_json, verify_package
from lab.sixmax.rules_probe import PRODUCT, RuleOracle, fixed_deck, observation

ROOT = Path(__file__).resolve().parents[1]
WORKER = ROOT / "adapters/riverline_sixmax/worker.py"


@pytest.fixture(scope="module")
def package(tmp_path_factory):
    destination = tmp_path_factory.mktemp("sixmax-release") / "package"
    result = subprocess.run([sys.executable, "scripts/package-sixmax.py", "--output", str(destination)],
                            cwd=ROOT, capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    verify_package(destination)
    for path in destination.rglob("*"):
        if path.is_file():
            assert b"\r" not in path.read_bytes(), path
    return destination


@pytest.fixture(scope="module")
def oracle():
    rules = RuleOracle()
    yield rules
    rules.close()


def run_worker(package, data):
    return subprocess.run([sys.executable, "-B", "-u", str(WORKER), str(package)],
                          input=data, capture_output=True, timeout=10)


def test_real_worker_strict_frames_and_restart(package, oracle):
    request = oracle.request(deck=fixed_deck({2: ["As", "Ad"]}))
    leaked = deepcopy(request)
    leaked["deck"] = []
    duplicate = json.dumps(request)[:-1] + ',"actor":2}'
    wire = (json.dumps(request) + "\n" + json.dumps(leaked) + "\n" + duplicate + "\n[]\n").encode()
    process = run_worker(package, wire)
    assert process.returncode == 0
    frames = [strict_json(line) for line in process.stdout.splitlines()]
    assert frames[0] == {"ready": True, "contract": "riverline-bot/2", "source": PROVIDER}
    assert frames[1]["ok"] and frames[1]["reply"]["action"] == {"kind": "raise", "amount": 250}
    assert all(not frame["ok"] for frame in frames[2:])
    assert b"ownCards" not in process.stdout and b"As" not in process.stdout
    client = Client(package)
    try:
        assert client.decide(request)["executed"] == PROVIDER
        client.close()
        assert client.decide(request)["executed"] == PROVIDER
    finally:
        client.close()


def test_observation_matches_current_product_request_schema(package, oracle):
    request = oracle.request()
    script = """import fs from 'node:fs';
import {botRequestSchema,botReplySchema} from './contracts/bot.ts';
const request=JSON.parse(fs.readFileSync(0,'utf8'));
botRequestSchema.parse(request);
console.log(JSON.stringify({requestAccepted:true,newProviderReplyAccepted:botReplySchema.safeParse({
requestId:request.requestId,handId:request.handId,revision:request.revision,sequence:request.sequence,
source:'sixmax-reference/0.2',action:{kind:'fold'},elapsedMs:1,fallback:null}).success}));"""
    result = subprocess.run(["node", "--import", "tsx", "--input-type=module", "-e", script],
                            cwd=PRODUCT, input=json.dumps(request), capture_output=True, text=True,
                            timeout=10)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"requestAccepted": True, "newProviderReplyAccepted": True}
    # The product explicitly accepts this versioned source; other sources remain rejected.


@pytest.mark.parametrize("damage", ["bytes", "extra-module", "bytecode", "manifest", "traversal"])
def test_tampered_package_never_executes(package, tmp_path, damage):
    bad = tmp_path / "damaged"
    shutil.copytree(package, bad)
    marker = tmp_path / "executed.txt"
    payload = f"from pathlib import Path\nPath({str(marker)!r}).write_text('executed')\n"
    if damage == "bytes":
        (bad / "sixmax_bot/__init__.py").write_text(payload)
    elif damage == "extra-module":
        (bad / "sixmax_bot/extra.py").write_text(payload)
    elif damage == "bytecode":
        cache = bad / "sixmax_bot/__pycache__"
        cache.mkdir()
        (cache / "runtime.cpython-313.pyc").write_bytes(b"unverified-bytecode")
    else:
        manifest = json.loads((bad / "manifest.json").read_text())
        if damage == "manifest":
            manifest["strengthVerified"] = True
        else:
            manifest["files"]["../escape.py"] = "0" * 64
        (bad / "manifest.json").write_text(json.dumps(manifest))
    result = run_worker(bad, b"")
    assert result.returncode != 0 and b'"ready"' not in result.stdout
    assert not marker.exists()
    with pytest.raises(ValueError):
        verify_package(bad)


def test_package_does_not_overwrite_existing_artifact(package, tmp_path):
    target = tmp_path / "owned-by-user"
    target.mkdir()
    marker = target / "keep.txt"
    marker.write_text("keep")
    result = subprocess.run([sys.executable, "scripts/package-sixmax.py", "--output", str(target)],
                            cwd=ROOT, capture_output=True, timeout=10)
    assert result.returncode != 0 and marker.read_text() == "keep"
    assert not (target / "manifest.json").exists()
    # The verified release can be packaged again without replacing any bytes.
    result = subprocess.run([sys.executable, "scripts/package-sixmax.py", "--output", str(package)],
                            cwd=ROOT, capture_output=True, timeout=10)
    assert result.returncode == 0


def test_worker_rejects_oversized_unterminated_and_nonfinite_input(package):
    for data in (b"x" * 65537 + b"\n", b"{}", b'{"x":NaN}\n'):
        result = run_worker(package, data)
        frames = [strict_json(line) for line in result.stdout.splitlines()]
        assert frames[0]["ready"]
        assert result.returncode != 0 or frames[1]["ok"] is False


def fault_command(mode):
    handshake = {"ready": True, "contract": "riverline-bot/2", "source": PROVIDER}
    code = f"""import json,sys,time
print({json.dumps(handshake)!r},flush=True)
mode={mode!r}
if mode=='blocked-input': time.sleep(3)
for line in sys.stdin:
 r=json.loads(line)
 if mode in ('silent','late'): time.sleep(3)
 if mode=='crash': sys.exit(2)
 if mode=='malformed': print('not-json',flush=True); continue
 if mode=='oversized': print('x'*16385,flush=True); continue
 p={{'requestId':r['requestId'],'handId':r['handId'],'revision':r['revision'],
    'sequence':r['sequence'],'source':'sixmax-reference/0.2',
    'action':{{'kind':'raise','amount':200}},'elapsedMs':1,'fallback':None}}
 if mode=='stale': p['handId']='00000000-0000-0000-0000-000000000000'
 if mode=='wrong-source': p['source']='hu-v2.2.2-experimental'
 if mode=='fractional': p['action']['amount']=200.5
 if mode=='bool-amount': p['action']['amount']=True
 if mode=='illegal': p['action']['amount']=10001
 if mode=='nan': p['elapsedMs']=float('nan')
 if mode=='extra-field': p['ownCards']=['As','Ad']
 if mode=='ready-instead': print({json.dumps(handshake)!r},flush=True); continue
 frame=json.dumps({{'ok':True,'reply':p}})
 print(frame,flush=True)
 if mode=='duplicate': print(frame,flush=True)
"""
    return [sys.executable, "-B", "-u", "-c", code]


@pytest.mark.parametrize("mode", ["silent", "late", "crash", "malformed", "oversized", "stale",
                                  "wrong-source", "fractional", "bool-amount", "illegal", "nan",
                                  "extra-field", "ready-instead", "blocked-input"])
def test_parent_faults_and_old_process_generation_are_isolated(package, oracle, mode):
    request = oracle.request()
    request["budgetMs"] = 50
    if mode == "blocked-input":
        # A schema-valid large frame tests a child that never drains stdin; it is not a valid hand.
        request["history"] = [{"actor": 2, "kind": "check", "street": 0}] * 300
        request["sequence"] = 300
    client = Client(package, fault_command(mode))
    try:
        client.start()
        previous = client.child
        started = perf_counter()
        result = client.decide(request)
        assert perf_counter() - started < 1
        assert result["executed"] == "legal-safe/1" and result["action"] == {"kind": "fold"}
        assert result["fallback"] and client.child is None and previous.poll() is not None
        client.command = None
        fresh = oracle.request(deck=fixed_deck({2: ["As", "Ad"]}))
        assert client.decide(fresh)["executed"] == PROVIDER
    finally:
        client.close()


def test_duplicate_response_and_wrong_startup_source_are_rejected(package, oracle):
    client = Client(package, fault_command("duplicate"))
    try:
        first = oracle.request()
        assert client.decide(first)["executed"] == PROVIDER
        second = {**first, "requestId": str(uuid4())}
        assert client.decide(second)["executed"] == "legal-safe/1"
    finally:
        client.close()
    client = Client(package, [sys.executable, "-u", "-c",
                             "print('{\"ready\":true,\"contract\":\"riverline-bot/2\",\"source\":\"wrong\"}',flush=True)"])
    with pytest.raises(ValueError, match="worker_handshake"):
        client.start()
    assert client.child is None


def test_36_synthetic_whole_hands_position_rotation_chip_conservation(package, oracle):
    client = Client(package)
    provider_decisions = 0
    fallbacks = Counter()
    try:
        client.start()
        for dealer in range(6):
            for hero_position in range(6):
                deck = fixed_deck(seed=dealer * 6 + hero_position)
                actions = []
                state = oracle.replay(actions, deck)
                hand_id = str(uuid4())
                for _ in range(100):
                    if state["complete"]:
                        break
                    actor = state["actor"]
                    if actor == hero_position:
                        action = {"kind": next(a["kind"] for a in state["legal"]
                                               if a["kind"] in ("check", "call"))}
                    else:
                        raw = observation(state, dealer, f"stable-physical-{(dealer - 5 + actor) % 6}", hand_id)
                        result = client.decide(raw)
                        assert result["executed"] == PROVIDER, (raw, result)
                        assert result["fallback"] not in ("policy_error", "local_deadline")
                        if result["fallback"]:
                            fallbacks[result["fallback"]] += 1
                        action = result["action"]
                        provider_decisions += 1
                    legal = next(a for a in state["legal"] if a["kind"] == action["kind"])
                    if action["kind"] == "raise":
                        assert type(action["amount"]) is int and legal["min"] <= action["amount"] <= legal["max"]
                    actions.append({"actor": actor, **action})
                    state = oracle.replay(actions, deck)
                assert state["complete"] and sum(state["stacks"]) == 60000
                assert sum(state["payoffs"]) == 0
        assert provider_decisions >= 100
        print(json.dumps({"syntheticHands": 36, "providerDecisions": provider_decisions,
                          "parentFallbacks": 0, "policyFallbacks": dict(fallbacks)}, sort_keys=True))
    finally:
        client.close()


def test_runtime_has_no_hu_network_database_or_solver_imports():
    imports = []
    for path in (ROOT / "sixmax_bot").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                imports.append(node.module or "")
    forbidden = ("hu_bot", "requests", "http", "urllib", "socket", "sqlite", "pokerkit", "chipzen", "solver")
    assert not any(name.startswith(forbidden) for name in imports)
