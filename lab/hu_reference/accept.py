"""B1 real-package acceptance. Final games/latency require Solver's released window."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import random
import subprocess
from time import perf_counter

from hu_cfr_reference import PROVIDER
from hu_cfr_reference.blueprint import SCHEMA_SHA, canonical, sha, strict_json
from hu_cfr_reference.client import Client
from hu_cfr_reference.contracts import legal_action
from hu_cfr_reference.frozen import FILES
from hu_cfr_reference.memory import working_set
from hu_cfr_reference.package import load_package
from lab.hu_pio_v1.harness import DECK, Rules, observation

ROOT = Path(__file__).resolve().parents[2]


def read(path):
    return strict_json(Path(path).read_bytes())


def require_released(path):
    if not Path(path).is_file() or read(path).get('status') != 'released':
        raise ValueError('compute-window-not-released; code/light tests only')


def node_request(rules, node, dealer, *, hand_key):
    actions = [{'actor': dealer if actor else 1 - dealer, 'kind': kind,
                **({'amount': amount} if kind == 'raise' else {})} for actor, kind, amount in node.path]
    view = rules.replay(list(DECK), actions, dealer=dealer)
    return observation(view, dealer=dealer, hand_key=hand_key, session_key=hand_key,
                       seed='reference-B1-fixed', budget=100)


def play(rules, players, deck, *, dealer, hand_key, seed, strict_faults=False):
    actions, origins, fallback = [], Counter(), Counter()
    for _ in range(200):
        view = rules.replay(deck, actions, dealer=dealer)
        if view['complete']:
            return {'payoffs': view['payoffs'], 'actions': actions,
                    'origins': dict(origins), 'fallbacks': dict(fallback)}
        request = observation(view, dealer=dealer, hand_key=hand_key, session_key=hand_key,
                              seed=seed, budget=100)
        reply = players[view['actor']].decide(request)
        legal_action(reply['action'], request)
        origin = reply.get('policy', {}).get('origin', 'frozen-core')
        origins[origin] += 1
        if reply.get('fallback'):
            fallback[reply['fallback']] += 1
        if strict_faults and (origin == 'legal-safe' or reply.get('policy', {}).get('coreFallback')):
            raise ValueError('unexpected-runtime-fault-in-B1-game')
        if strict_faults and reply.get('fallback') and not (
                reply['fallback'] in ('off-tree', 'zero-reach', 'postflop-frozen-core', 'unavailable-prefix-policy')
                or reply['fallback'].startswith('unavailable:')):
            raise ValueError('unexpected-policy-fallback-in-B1-game')
        actions.append({'actor': view['actor'], **reply['action']})
    raise ValueError('whole_hand_action_limit')


def coverage(rules, client, runtime):
    rows = []
    for node in sorted(runtime.blueprint.nodes.values(), key=lambda n: n.offset):
        for dealer in (0, 1):
            base = node_request(rules, node, dealer, hand_key=f'B1-{runtime.blueprint.id}-{node.offset}')
            counts, fallbacks = Counter(), Counter()
            for combo in runtime.blueprint.combo_order:
                request = {**base, 'ownCards': [combo[:2], combo[2:]]}
                expected = runtime.decide(request)
                reply = client.decide(request)
                if reply['source'] != PROVIDER or reply['action'] != expected['action'] or reply['fallback'] != expected['fallback']:
                    raise ValueError('worker/offline coverage mismatch')
                if reply['policy'].get('coreFallback') or reply['policy']['origin'] == 'legal-safe':
                    raise ValueError('unexpected coverage runtime fallback')
                if reply['fallback'] and not (reply['fallback'] in ('zero-reach', 'unavailable-prefix-policy')
                                              or reply['fallback'].startswith('unavailable:')):
                    raise ValueError('unexpected_tree_in_policy_fallback')
                legal_action(reply['action'], request)
                counts[reply['policy']['origin']] += 1
                if reply['fallback']:
                    fallbacks[reply['fallback']] += 1
            rows.append({'offset': node.offset, 'dealer': dealer, 'combos': 1326,
                         'origins': dict(counts), 'expectedFallbacks': dict(fallbacks)})
    return rows


def mixture(rules, client, runtime):
    selected = []
    for node in sorted(runtime.blueprint.nodes.values(), key=lambda n: n.offset):
        if node.rows is None:
            continue
        width = len(node.actions)
        for class_index, label in enumerate(runtime.blueprint.class_order):
            probabilities = list(node.rows[class_index * width:(class_index + 1) * width])
            if sum(.01 <= p <= .99 for p in probabilities) < 2:
                continue
            found = next((combo for ci, combo in enumerate(runtime.blueprint.combo_order)
                          if runtime.blueprint.combo_classes[ci] == class_index
                          and node.own_mass is not None and node.own_mass[ci] > 0
                          and node.opponent_compatible[ci] > 0), None)
            if found:
                selected.append((node, label, found, probabilities))
            if len(selected) == 3:
                break
        if len(selected) == 3:
            break
    if len(selected) != 3:
        raise ValueError('three_non_degenerate_mixture_rows_required')
    result = []
    for node, label, combo, probabilities in selected:
        request = node_request(rules, node, 1, hand_key=f'B1-mix-{node.offset}-{label}')
        request['ownCards'] = [combo[:2], combo[2:]]
        counts = [0] * len(node.actions)
        keys = [{'kind': k, **({'amount': v} if k == 'raise' else {})} for k, v in node.actions]
        for seed in range(10000):
            request['seed'] = f'B1-mixing-preregistered-{seed:05d}'
            reply = client.decide(request)
            if reply['fallback'] is not None:
                raise ValueError('unexpected_mixture_fallback')
            counts[keys.index(reply['action'])] += 1
        tolerances = [max(.01, 5 * math.sqrt(p * (1 - p) / 10000)) for p in probabilities]
        if any(abs(count / 10000 - p) > tolerance for count, p, tolerance in zip(counts, probabilities, tolerances)):
            raise ValueError('mixture_frequency_gate_failed')
        first = client.decide(request)['action']
        if client.decide(request)['action'] != first:
            raise ValueError('duplicate_decision_changed')
        result.append({'offset': node.offset, 'class': label, 'combo': combo,
                       'seedPattern': 'B1-mixing-preregistered-00000..09999', 'samples': 10000,
                       'probabilities': probabilities, 'counts': counts, 'tolerances': tolerances})
    return result


def latency(rules, client, runtime):
    root = runtime.blueprint.nodes[()]
    base = node_request(rules, root, 1, hand_key='B1-overlay-latency-fixed')
    combo = next(c for c in runtime.blueprint.combo_order
                 if runtime.blueprint.distribution(root, [c[:2], c[2:]])[1] is None)
    base['ownCards'] = [combo[:2], combo[2:]]
    for _ in range(100):
        if client.decide(base)['fallback']:
            raise ValueError('latency_warmup_fallback')
    timings = []
    for index in range(10000):
        base['seed'] = f'B1-latency-{index}'
        started = perf_counter()
        reply = client.decide(base)
        timings.append((perf_counter() - started) * 1000)
        if reply['fallback'] is not None or reply['policy']['origin'] != 'cfr-preflop':
            raise ValueError('latency_budget_or_coverage_fallback')
    timings.sort()
    quantile = lambda q: timings[math.ceil(q * len(timings)) - 1]
    result = {'samples': len(timings), 'warmup': 100, 'budgetMs': 100,
              'P50ms': quantile(.5), 'P95ms': quantile(.95), 'P99ms': quantile(.99),
              'maxMs': max(timings), 'coldStartMs': client.cold_ms,
              'additionalBlueprintRssBytes': client.ready['metrics']['additionalBlueprintRssBytes'],
              'workerPid': client.ready['pid'], 'launcherPid': client.child.pid,
              'workerMemory': working_set(client.ready['pid']), 'method': 'parent wall clock including JSONL roundtrip'}
    if (result['P99ms'] > 20 or result['maxMs'] > 100 or result['coldStartMs'] > 2000
            or result['additionalBlueprintRssBytes'] is None
            or result['additionalBlueprintRssBytes'] > 64 * 1024 * 1024):
        raise ValueError('B1_resource_gate_failed: ' + json.dumps(result))
    return result


def run(bundle_file, window, product, output, *, reuse=None):
    require_released(window)
    bundles = read(bundle_file)
    if bundles['schemaSha256'] != SCHEMA_SHA or len(bundles['scenarios']) != 2:
        raise ValueError('two_real_published_scenarios_required')
    handoff_data = Path(bundles['handoffPath']).read_bytes()
    if sha(handoff_data) != bundles['handoffSha256'] or strict_json(handoff_data).get('status') != 'complete':
        raise ValueError('handoff_identity_or_status_changed')
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    receipt = {'stage': 'B1', 'status': 'running', 'productCommit': subprocess.check_output(
        ['git', 'rev-parse', 'HEAD'], cwd=product, text=True).strip(),
        'rulesHelperSha256': sha((Path(product) / 'engines/rules/helper.py').read_bytes()),
        'sourceCommit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
        'sourceDiff': subprocess.check_output(['git', 'status', '--short'], cwd=ROOT, text=True).strip(),
        'schemaSha256': SCHEMA_SHA, 'handoffSha256': bundles['handoffSha256'],
        'computeWindowSha256': sha(Path(window).read_bytes()), 'scenarios': [],
        'strengthVerified': False, 'productIntegrated': False, 'frozenCoreHashes': FILES}
    started = perf_counter()
    rules = Rules(product)
    try:
        previous = read(reuse) if reuse else None
        if previous and (previous.get('status') != 'passed'
                         or previous['handoffSha256'] != bundles['handoffSha256']
                         or previous['rulesHelperSha256'] != receipt['rulesHelperSha256']):
            raise ValueError('reuse_evidence_identity_mismatch')
        for bundle in bundles['scenarios']:
            runtime, _, _ = load_package(bundle['path'], bundle['manifestSha256'])
            client = Client(bundle['path'], bundle['manifestSha256'])
            row = {'id': runtime.blueprint.id, 'package': bundle, 'status': 'running'}
            scenario_index = len(receipt['scenarios'])
            receipt['scenarios'].append(row)
            try:
                if previous:
                    old = next(s for s in previous['scenarios'] if s['id'] == row['id'])
                    old_manifest_bytes = (Path(old['package']['path']) / 'manifest.json').read_bytes()
                    if sha(old_manifest_bytes) != old['package']['manifestSha256']:
                        raise ValueError('prior_manifest_identity_changed')
                    old_manifest = strict_json(old_manifest_bytes)
                    current_manifest = read(Path(bundle['path']) / 'manifest.json')
                    required = ['blueprint.json', 'schema.json'] + [
                        'hu_cfr_reference/' + name for name in ('blueprint.py', 'runtime.py', 'contracts.py', 'frozen.py')]
                    required += ['core/' + name for name in FILES]
                    if any(old_manifest['files'][name] != current_manifest['files'][name] for name in required):
                        raise ValueError('changed_policy_or_data_invalidates_reuse')
                    row.update({key: old[key] for key in ('coverage', 'mixing', 'completeHands',
                                                        'wholeHandOrigins', 'expectedWholeHandFallbacks')})
                    row['reusedEvidence'] = {'path': str(Path(reuse).resolve()),
                                             'sha256': sha(Path(reuse).read_bytes()),
                                             'scope': 'unchanged policy/data/core and rules; latency and process cleanup rechecked'}
                    row['latency'] = latency(rules, client, runtime)
                    repeat = node_request(rules, runtime.blueprint.nodes[()], 1, hand_key='B1-restart')
                    before = client.decide(repeat)['action']
                    client.close()
                    client.start()
                    if client.decide(repeat)['action'] != before:
                        raise ValueError('restart_changed_decision')
                    row.update(restartReplay='passed', status='passed')
                    continue
                print(json.dumps({'phase': 'coverage', 'scenario': row['id']}), flush=True)
                row['coverage'] = coverage(rules, client, runtime)
                print(json.dumps({'phase': 'mixing', 'scenario': row['id']}), flush=True)
                row['mixing'] = mixture(rules, client, runtime)
                row['latency'] = latency(rules, client, runtime)
                hands = []
                for seed in (2026120201, 2026120203, 2026120207, 2026120211, 2026120213):
                    rng = random.Random(seed)
                    for index in range(10):
                        deck = rng.sample(list(DECK), 52)
                        for dealer in (0, 1):
                            hands.append(play(rules, [client, client], deck, dealer=dealer,
                                              hand_key=f'B1-{row["id"]}-{seed}-{index}-{dealer}',
                                              seed=f'B1-private-policy-{seed}', strict_faults=True))
                row['completeHands'] = len(hands)
                row['wholeHandOrigins'] = dict(sum((Counter(h['origins']) for h in hands), Counter()))
                row['expectedWholeHandFallbacks'] = dict(sum((Counter(h['fallbacks']) for h in hands), Counter()))
                repeat = node_request(rules, runtime.blueprint.nodes[()], 1, hand_key='B1-restart')
                before = client.decide(repeat)['action']
                client.close()
                client.start()
                if client.decide(repeat)['action'] != before:
                    raise ValueError('restart_changed_decision')
                row['restartReplay'] = 'passed'
                (output / f'scenario-{scenario_index}-hands.json').write_bytes(canonical(hands) + b'\n')
                row['status'] = 'passed'
            finally:
                client.close()
                runtime.core.close()
        receipt['status'] = 'passed'
    except Exception as error:
        receipt.update(status='failed', error=f'{type(error).__name__}: {error}')
    finally:
        rules.close()
        receipt['elapsedSeconds'] = perf_counter() - started
        (output / 'B1-receipt.json').write_bytes(canonical(receipt) + b'\n')
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundles', type=Path, required=True)
    parser.add_argument('--window', type=Path, required=True)
    parser.add_argument('--product', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--reuse-unchanged-evidence', type=Path)
    args = parser.parse_args()
    result = run(args.bundles, args.window, args.product, args.output,
                 reuse=args.reuse_unchanged_evidence)
    print(json.dumps({'status': result['status'], 'output': str(args.output)}))
    raise SystemExit(0 if result['status'] == 'passed' else 1)


if __name__ == '__main__':
    main()
