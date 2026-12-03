"""B3 paired experiments. Arm identity includes scenario/package, never provider alone."""
import argparse
from collections import Counter
import json
from pathlib import Path
import random
import subprocess
import sys
from time import perf_counter

from hu_cfr_reference.blueprint import canonical, sha
from hu_cfr_reference.client import Client
from hu_cfr_reference.contracts import legal_action
from lab.hu_pio_v1.harness import DECK, JsonProcess, Rules, observation
from lab.hu_reference.accept import require_released
from lab.hu_reference.pilot import BASELINE, STYLE, Peer, prepare_baseline, statistics_for

ROOT = Path(__file__).resolve().parents[2]
PLAN_SHA = '27a527606b6b2e0a4606974928e9ce51c19d00f4b600e01920764a6cdd7d7cf7'


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def plan_at(path):
    data = Path(path).read_bytes()
    if sha(data) != PLAN_SHA:
        raise ValueError('shared_plan_hash_mismatch')
    return json.loads(data)


class SnapshotRules(Rules):
    def __init__(self, product, helper):
        product = Path(product)
        self.process = JsonProcess([str(product / '.venv-rules/Scripts/python.exe'), '-B', '-u', str(helper)], product)


def register(phase, plan_path, bundles_path, product, window, output, guard_bundle=None, oracle=None):
    plan = plan_at(plan_path)
    experiment = plan['experiments'][0 if phase == 'A' else 1]
    bundles = read(bundles_path)
    old = next(s for s in bundles['scenarios'] if s['scenarioId'] == 'old-limp')
    new = next(s for s in bundles['scenarios'] if s['scenarioId'] == 'new-no-rake') if phase == 'A' else read(guard_bundle)
    arms = [{'armId': 'Cold' if phase == 'A' else 'C0', 'kind': 'base', 'scenario': 'old-limp', **old},
            {'armId': 'Cnew' if phase == 'A' else 'C1', 'kind': 'base' if phase == 'A' else 'guard',
             'scenario': 'new-no-rake' if phase == 'A' else 'old-limp', **new}]
    b2 = read(Path(product) / '.data/reference-candidates/hu-experience-bot-20261202/B2-registration-v1.json')
    for name in ('lab/hu_reference/style_worker.py', 'lab/hu_reference/pilot.py',
                 'adapters/riverline/worker.py', 'adapters/riverline/source.json'):
        original = next(d for p, d in b2['inputHashes'].items() if p.replace('\\', '/').endswith('/' + name))
        if sha((ROOT / name).read_bytes()) != original:
            raise ValueError('B2_opponent_or_baseline_changed')
    for arm in arms:
        if sha((Path(arm['path']) / 'manifest.json').read_bytes()) != arm['manifestSha256']:
            raise ValueError('arm_package_identity')
    files = [Path(__file__), ROOT / 'lab/hu_reference/pilot.py', ROOT / 'lab/hu_reference/style_worker.py',
             ROOT / 'adapters/riverline/worker.py', ROOT / 'adapters/riverline/source.json',
             Path(product) / 'engines/rules/helper.py']
    if phase == 'B':
        files += list((ROOT / 'hu_cfr_guard').glob('*.py'))
    result = {'contract': 'riverline-hu-b3-registration/1', 'phase': phase, 'experiment': experiment,
              'planPath': str(Path(plan_path).resolve()), 'planSha256': PLAN_SHA,
              'sourceCommit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
              'productRoot': str(Path(product).resolve()), 'window': str(Path(window).resolve()),
              'arms': arms, 'opponents': plan['opponents'], 'budgetMs': 100,
              'inputHashes': {str(p.resolve()): sha(p.read_bytes()) for p in files},
              'oracle': read(oracle) if oracle else None,
              'statistics': 'per-opponent paired-deal normal 95% CI, exploratory; no result-dependent extension',
              'faultRule': 'incomplete on fault; never discard a failed deal', 'strengthVerified': False}
    if oracle:
        result['oraclePath'] = str(Path(oracle).resolve())
        result['oracleSha256'] = sha(Path(oracle).read_bytes())
    with Path(output).open('xb') as stream:
        stream.write(canonical(result) + b'\n')
    return result


def play_variant(rules, arm_client, opponent, hero, deck, dealer, hand_key, seed):
    actions, trace, own, other = [], [], Counter(), Counter()
    for _ in range(200):
        view = rules.replay(deck, actions, dealer=dealer)
        if view['complete']:
            return view['payoffs'][hero] / 100, own, other, trace
        r = observation(view, dealer=dealer, hand_key=hand_key, session_key=hand_key, seed=seed, budget=100)
        client = arm_client if view['actor'] == hero else opponent
        reply = client.decide(r)
        legal_action(reply['action'], r)
        if reply.get('policy', {}).get('origin') == 'legal-safe' or reply.get('policy', {}).get('coreFallback'):
            raise ValueError('unexpected_runtime_fault')
        if reply.get('fallback') and not (reply['fallback'] in ('off-tree', 'zero-reach', 'postflop-frozen-core',
                                                               'unavailable-prefix-policy')
                or reply['fallback'].startswith('unavailable:')):
            raise ValueError('unexpected_policy_fallback')
        counter = own if view['actor'] == hero else other
        counter['allDecisions'] += 1
        counter['preflopDecisions'] += r['street'] == 0
        counter['overlayDecisions'] += reply.get('policy', {}).get('origin') == 'cfr-preflop'
        if reply.get('fallback'):
            counter['fallback:' + reply['fallback']] += 1
        guard = reply.get('guard')
        if guard:
            counter['guard:' + guard['status']] += 1
            if guard['status'] in ('deadline', 'incomplete', 'base-fault') or guard['status'].startswith('error:'):
                raise ValueError('guard_proof_runtime_fault')
        if guard and guard.get('triggered'):
            counter['guardTriggers'] += 1
            counter['guardLowerBoundsCentibb'] += guard['lowerBoundCentibb']
        trace.append({'actor': view['actor'], 'street': view['street'], 'action': reply['action'],
                      'guard': guard, 'pot': r['pot']})
        actions.append({'actor': view['actor'], **reply['action']})
    raise ValueError('hand_action_limit')


def first_divergence(control, treatment):
    for index, (base, new) in enumerate(zip(control, treatment)):
        if base['actor'] != new['actor'] or base['street'] != new['street']:
            raise ValueError('state_diverged_without_action_change')
        if base['action'] != new['action']:
            guard = new.get('guard') or {}
            if (base['action'] != {'kind': 'fold'} or new['action'] != {'kind': 'call'}
                    or not guard.get('triggered') or not guard.get('complete')
                    or guard.get('canLose') is not False or guard.get('opponentCombosChecked') != 990
                    or guard.get('lowerBoundCentibb', 0) < 1):
                raise ValueError('non_guard_first_action_divergence')
            return {'decisionIndex': index, 'actor': new['actor'], 'street': new['street'], 'proof': guard}
    if len(control) != len(treatment):
        raise ValueError('transcript_length_diverged_without_action_change')
    return None


def run(spec_path, output):
    spec = read(spec_path)
    plan_at(spec['planPath'])
    require_released(spec['window'])
    for path, digest in spec['inputHashes'].items():
        if sha(Path(path).read_bytes()) != digest:
            raise ValueError('registered_code_or_rules_changed')
    phase, experiment = spec['phase'], spec['experiment']
    plan = plan_at(spec['planPath'])
    if experiment != plan['experiments'][0 if phase == 'A' else 1] or spec['budgetMs'] != 100:
        raise ValueError('registered_experiment_changed')
    out = Path(output).resolve(); out.mkdir(parents=True, exist_ok=False)
    helper = Path(spec['productRoot']) / 'engines/rules/helper.py'
    (out / 'rules-helper.py').write_bytes(helper.read_bytes())
    started = perf_counter()
    receipt = {'stage': 'B3' + phase, 'status': 'running', 'sourceCommit': spec['sourceCommit'],
               'registrationSha256': sha(Path(spec_path).read_bytes()), 'opponents': [],
               'arms': spec['arms'], 'strengthVerified': False, 'defaultChanged': False}
    rules = SnapshotRules(spec['productRoot'], out / 'rules-helper.py')
    clients, opponent, partial = {}, None, []
    try:
        baseline_command = prepare_baseline(out / 'baseline-package')
        for arm in spec['arms']:
            if arm['kind'] == 'guard':
                from hu_cfr_guard.client import GuardClient
                clients[arm['armId']] = GuardClient(arm['path'], arm['manifestSha256'])
            else:
                clients[arm['armId']] = Client(arm['path'], arm['manifestSha256'])
        control_id, treatment_id = [a['armId'] for a in spec['arms']]
        for opponent_id in spec['opponents']:
            opponent = Peer(baseline_command if opponent_id == BASELINE else
                            [sys.executable, '-B', '-u', '-m', 'lab.hu_reference.style_worker'], opponent_id)
            partial, totals, divergences = [], {a['armId']: Counter() for a in spec['arms']}, []
            row = {'id': opponent_id, 'status': 'running'}; receipt['opponents'].append(row)
            for seed in experiment['seeds']:
                rng = random.Random(seed)
                for index in range(experiment['pairsPerSeedPerOpponent']):
                    deck, values = rng.sample(list(DECK), 52), {key: [] for key in clients}
                    order = list(clients) if index % 2 == 0 else list(reversed(clients))
                    for hero in (0, 1):
                        traces = {}
                        key = f'B3{phase}-{opponent_id}-{seed}-{index}-hero{hero}'
                        for arm_id in order:
                            payoff, own, _, trace = play_variant(rules, clients[arm_id], opponent, hero, deck,
                                                                index % 2, key, f'B3-{phase}-private-{seed}-{index}')
                            values[arm_id].append(payoff); totals[arm_id].update(own); traces[arm_id] = trace
                        if phase == 'B':
                            divergence = first_divergence(traces[control_id], traces[treatment_id])
                            if divergence:
                                divergences.append({'seed': seed, 'index': index, 'hero': hero,
                                                    'actualPairedHandNetDeltaBB': values[treatment_id][-1] - values[control_id][-1],
                                                    **divergence})
                    delta = (sum(values[treatment_id]) - sum(values[control_id])) / 2
                    partial.append({'seed': seed, 'index': index, 'armNetBB': values, 'pairedDeltaBB': delta})
                    if (index + 1) % 100 == 0:
                        print(json.dumps({'opponent': opponent_id, 'seed': seed, 'pairs': len(partial)}), flush=True)
            row.update(status='complete', **statistics_for([p['pairedDeltaBB'] for p in partial]),
                       perSeed=[{'seed': seed, **statistics_for([p['pairedDeltaBB'] for p in partial if p['seed'] == seed])}
                                for seed in experiment['seeds']],
                       armCounts=[{'armId': a['armId'], 'scenario': a['scenario'],
                                   'manifestSha256': a['manifestSha256'], 'counts': dict(totals[a['armId']])}
                                  for a in spec['arms']], firstDivergences=divergences,
                       actualHands=len(partial) * 4)
            (out / f'opponent-{len(receipt["opponents"])}-pairs.json').write_bytes(canonical(partial) + b'\n')
            opponent.close(); opponent = None
        receipt['status'] = 'complete'
    except Exception as error:
        receipt.update(status='incomplete', error=f'{type(error).__name__}: {error}')
        (out / 'partial-completed-pairs.json').write_bytes(canonical(partial) + b'\n')
    finally:
        for client in list(clients.values()) + ([opponent] if opponent else []):
            client.close()
        rules.close(); receipt['elapsedSeconds'] = perf_counter() - started
        (out / 'receipt.json').write_bytes(canonical(receipt) + b'\n')
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='op', required=True)
    reg = sub.add_parser('register')
    for name in ('plan', 'bundles', 'product', 'window', 'output'):
        reg.add_argument('--' + name, type=Path, required=True)
    reg.add_argument('--phase', choices=('A', 'B'), required=True)
    reg.add_argument('--guard-bundle', type=Path)
    reg.add_argument('--oracle', type=Path)
    exe = sub.add_parser('run'); exe.add_argument('--spec', type=Path, required=True); exe.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.op == 'register':
        register(args.phase, args.plan, args.bundles, args.product, args.window, args.output, args.guard_bundle, args.oracle)
        print(json.dumps({'registered': str(args.output), 'phase': args.phase}))
    else:
        result = run(args.spec, args.output); print(json.dumps({'status': result['status'], 'output': str(args.output)}))
        raise SystemExit(0 if result['status'] == 'complete' else 1)


if __name__ == '__main__':
    main()
