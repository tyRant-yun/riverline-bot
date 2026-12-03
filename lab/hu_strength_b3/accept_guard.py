"""B3B gates; --light validates oracle/proof without final timing or games."""
import argparse
from copy import deepcopy
from itertools import combinations
import json
import math
import platform
from pathlib import Path
import shutil
import subprocess
import sys
from time import perf_counter

from hu_cfr_guard.client import GuardClient
from hu_cfr_guard.package import load_package, verify
from hu_cfr_reference.blueprint import DECK, canonical, sha
from hu_cfr_reference.client import Client
from hu_cfr_reference.frozen import FILES
from hu_cfr_reference.memory import working_set
from lab.hu_reference.accept import node_request, require_released
from lab.hu_pio_v1.harness import Rules
from .experiment import ROOT, read


def oracle_at(path):
    handoff = read(path)
    if handoff.get('status') != 'complete' or handoff.get('contract') != 'riverline-hu-terminal-guard-cases/1':
        raise ValueError('oracle-handoff-contract')
    for prefix in ('cases', 'receipt'):
        p = Path(handoff[prefix + 'Path'])
        if not p.is_absolute() or sha(p.read_bytes()) != handoff[prefix + 'Sha256']:
            raise ValueError('oracle-artifact-identity')
    cases, receipt = read(handoff['casesPath']), read(handoff['receiptPath'])
    if cases['contract'] != handoff['contract'] or receipt.get('status') != 'passed':
        raise ValueError('oracle-not-passed')
    return handoff, cases['cases']


def flip(request):
    r = deepcopy(request)
    r['actor'], r['dealerSeat'] = 1-r['actor'], 1-r['dealerSeat']
    for key in ('stacks', 'startingStacks', 'bets', 'active'):
        r[key].reverse()
    for event in r['history']:
        event['actor'] = 1-event['actor']
    return r


def oracle_gate(runtime, cases):
    rows = []
    for case in cases:
        for swapped in (False, True):
            r = flip(case['input']) if swapped else deepcopy(case['input'])
            expected = case['expected']
            proof = runtime.guard.prove(r, perf_counter() + 1)
            eligible = runtime.guard.eligible(r)
            if eligible != (expected['eligibility'] == 'eligible'):
                raise ValueError('oracle-eligibility:' + case['id'])
            if eligible:
                if proof['canLose'] != expected['canLose'] or proof['minEquity'] != expected['minEquity']:
                    raise ValueError('oracle-equity:' + case['id'])
                if proof['lowerBoundCentibb'] != expected['callMinusFoldLowerBoundCentibb']:
                    raise ValueError('oracle-price:' + case['id'])
                if not expected['canLose'] and (not proof['complete'] or proof['opponentCombosChecked'] != 990):
                    raise ValueError('oracle-incomplete-positive:' + case['id'])
            base = runtime.base.decide(r)
            new = runtime.decide(r)
            should = base['action'] == {'kind': 'fold'} and expected['overrideBaseFold']
            if new['action'] != ({'kind': 'call'} if should else base['action']) or new['guard']['triggered'] != should:
                raise ValueError('oracle-action:' + case['id'])
            dist = runtime.probabilities(r)[0]
            if r['street'] == 3 and not any(a == new['action'] and p == 1 for a, p in dist):
                raise ValueError('oracle-offline-policy:' + case['id'])
            rows.append({'id': case['id'], 'swapped': swapped, 'baseAction': base['action'],
                         'action': new['action'], 'proof': proof, 'triggered': should})
    return rows


def faults(bundle, ready, r, out):
    outcomes = []
    valid = {**{k: r[k] for k in ('requestId', 'handId', 'revision', 'sequence')},
             'source': 'hu-cfr-reference/0.2', 'action': {'kind': 'call'}, 'elapsedMs': 1,
             'fallback': 'postflop-frozen-core', 'policy': {'origin': 'frozen-core',
             'blueprintId': ready['scenarioId'], 'blueprintSha256': ready['blueprintSha256'],
             'treeHash': ready['treeHash'], 'sourceSha256': ready['sourceSha256'], 'nodeOffset': None, 'coreFallback': None},
             'switchPoint': {'sequence': 2, 'street': 1, 'reason': 'postflop-frozen-core'},
             'guard': {'status': 'proved', 'triggered': True, 'complete': True, 'canLose': False,
                       'opponentCombosChecked': 990, 'minEquity': .5, 'lowerBoundCentibb': 100}}
    for kind in ('late', 'crash', 'wrong-source', 'illegal-action', 'stale', 'partial-proof'):
        reply = deepcopy(valid)
        if kind == 'wrong-source': reply['source'] = 'hu-cfr-reference/0.1'
        if kind == 'illegal-action': reply['action'] = {'kind': 'raise', 'amount': 1000000}
        if kind == 'stale': reply['sequence'] += 1
        if kind == 'partial-proof': reply['guard']['opponentCombosChecked'] = 989
        code = 'import json,sys,time\nprint(' + repr(json.dumps(ready)) + ',flush=True)\n'
        code += 'sys.stdin.readline()\n'
        code += 'time.sleep(.15)\n' if kind == 'late' else 'sys.exit(1)\n' if kind == 'crash' else ''
        code += 'print(' + repr(json.dumps({'ok': True, 'reply': reply})) + ',flush=True)\nsys.stdin.read()\n'
        client = GuardClient(bundle['path'], bundle['manifestSha256'], command=[sys.executable, '-B', '-u', '-c', code])
        try:
            client.decide(r)
            raise AssertionError('fault-not-rejected:' + kind)
        except (ValueError, TimeoutError):
            if client.child is not None:
                raise AssertionError('poisoned-worker-survived')
            outcomes.append(kind)
        finally:
            client.close()
    corrupt = out / 'corrupt-package'
    shutil.copytree(bundle['path'], corrupt)
    with (corrupt / 'base/blueprint.json').open('ab') as stream:
        stream.write(b' ')
    try:
        verify(corrupt, bundle['manifestSha256'])
        raise AssertionError('corruption-not-rejected')
    except ValueError:
        outcomes.append('corrupt-base')
    for key, value in (('expected', {'overrideBaseFold': True}), ('opponentCards', ['As', 'Ad']), ('futureBoard', []),
                       ('originPlayers', 6)):
        bad = deepcopy(r); bad[key] = value
        from hu_cfr_reference.contracts import validate
        try:
            validate(bad)
            raise AssertionError('private-or-unsupported-not-rejected')
        except ValueError:
            outcomes.append('reject:' + key)
    return outcomes


def run(bundle_path, oracle, window, product, output, light=False):
    if not light:
        require_released(window)
    bundle = read(bundle_path)
    handoff, cases = oracle_at(oracle)
    out = Path(output).resolve(); out.mkdir(parents=True, exist_ok=False)
    result = {'stage': 'B3B-engineering', 'status': 'running', 'lightOnly': light, 'bundle': bundle,
              'sourceCommit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
              'oracleHandoffSha256': sha(Path(oracle).read_bytes()), 'oracle': handoff,
              'environment': {'python': sys.version, 'platform': platform.platform(), 'processor': platform.processor()},
              'strengthVerified': False}
    runtime, _, _ = load_package(bundle['path'], bundle['manifestSha256'])
    client = base_client = rules = None
    try:
        result['oracleRows'] = oracle_gate(runtime, cases)
        if light:
            result['status'] = 'passed-light-only'
            return result
        client = GuardClient(bundle['path'], bundle['manifestSha256'])
        base_client = Client(Path(bundle['path']) / 'base', bundle['baseManifestSha256'])
        rules = Rules(product)
        total = 0
        for node in sorted(runtime.blueprint.nodes.values(), key=lambda n: n.offset):
            # Full physical-combo parity at root, representative class controls at every other prefix.
            combos = runtime.blueprint.combo_order if not node.path else [next(c for ci, c in enumerate(runtime.blueprint.combo_order)
                if runtime.blueprint.combo_classes[ci] == k) for k in range(169)]
            for dealer in (0, 1):
                r = node_request(rules, node, dealer, hand_key=f'B3B-parity-{node.offset}-{dealer}')
                for combo in combos:
                    r['ownCards'] = [combo[:2], combo[2:]]
                    old, new = base_client.decide(r), client.decide(r)
                    if old['action'] != new['action'] or old['fallback'] != new['fallback'] or new['guard']['triggered']:
                        raise ValueError('outside-guard-parity')
                    if old['policy']['coreFallback'] or new['policy']['coreFallback']:
                        raise ValueError('parity-core-fault')
                    total += 1
        result['outsideGuardWorkerParity'] = total
        worker_cases = []
        for case in cases:
            for swapped in (False, True):
                r = flip(case['input']) if swapped else deepcopy(case['input'])
                old, new = base_client.decide(r), client.decide(r)
                should = old['action'] == {'kind': 'fold'} and case['expected']['overrideBaseFold']
                if new['action'] != ({'kind': 'call'} if should else old['action']):
                    raise ValueError('worker-oracle-action')
                if new['guard']['triggered'] != should:
                    raise ValueError('worker-oracle-trigger')
                if client.decide(r)['action'] != new['action']:
                    raise ValueError('duplicate-changed')
                worker_cases.append({'id': case['id'], 'swapped': swapped, 'baseAction': old['action'], 'reply': new})
        result['workerOracleRows'] = worker_cases
        r = deepcopy(cases[0]['input'])
        repeat = client.decide(r)['action']; client.close(); client.start()
        if client.decide(r)['action'] != repeat:
            raise ValueError('restart-changed')
        for depth in (5000, 3000, 2000):
            q = deepcopy(r); q['startingStacks'] = [depth, depth]
            q['stacks'] = [depth-1100, depth-100]
            old, new = base_client.decide(q), client.decide(q)
            if old['action'] != new['action'] or new['guard']['triggered']:
                raise ValueError('short-depth-guard-used')
        result['shortDepthParity'] = [50, 30, 20]
        result['faultsRejected'] = faults(bundle, client.ready, r, out)
        # Royal-board pressure: 300 distinct valid hero combinations, hence cache misses and evictions.
        holes = list(combinations([c for c in DECK if c not in r['board']], 2))[:300]
        timings, before, cache = [], working_set(client.ready['pid']), None
        for hole in holes:
            q = {**r, 'ownCards': list(hole)}
            started = perf_counter(); reply = client.decide(q)
            timings.append((perf_counter()-started)*1000)
            if not reply['guard']['triggered'] or reply['guard']['opponentCombosChecked'] != 990:
                raise ValueError('pressure-proof-not-complete')
            cache = reply['guard']['cache']
        timings.sort()
        quantile = lambda p: timings[math.ceil(len(timings)*p)-1]
        result['resources'] = {'samples': len(timings), 'budgetMs': 100, 'P50ms': quantile(.5),
            'P95ms': quantile(.95), 'P99ms': quantile(.99), 'maxMs': max(timings), 'coldMs': client.cold_ms,
            'beforePressure': before, 'afterPressure': working_set(client.ready['pid']), 'cache': cache,
            'coverage': '300 distinct royal-board complete 990-opponent proofs; JSONL parent roundtrip'}
        if quantile(.99) > 50 or max(timings) > 100 or client.cold_ms > 2000:
            raise ValueError('guard-resource-target')
        if cache['entries'] > 128 or cache['accountedBytes'] > 262144:
            raise ValueError('guard-cache-bound')
        for name, expected in FILES.items():
            if sha((ROOT / 'submission/hu_bot' / name).read_bytes()) != expected:
                raise ValueError('frozen-core-changed')
        result['frozenCoreHashes'] = FILES
        result['status'] = 'passed'
    except Exception as error:
        result.update(status='failed', error=f'{type(error).__name__}: {error}')
    finally:
        runtime.core.close()
        for item in (client, base_client, rules):
            if item is not None:
                item.close()
        (out / 'receipt.json').write_bytes(canonical(result) + b'\n')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('bundle', 'oracle', 'window', 'product', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--light', action='store_true')
    args = parser.parse_args()
    result = run(args.bundle, args.oracle, args.window, args.product, args.output, args.light)
    print(json.dumps({k: result[k] for k in ('stage', 'status')}))
    if 'error' in result: print(result['error'])
    raise SystemExit(0 if result['status'].startswith('passed') else 1)
