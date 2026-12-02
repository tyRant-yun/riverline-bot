"""Frozen, paired-deck B2 pilot. Negative/uncertain results are successful measurements."""
import argparse
from collections import Counter
import json
import math
import os
from pathlib import Path
import queue
import random
import statistics
import subprocess
import sys
import threading
from time import perf_counter

from hu_cfr_reference import PROVIDER
from hu_cfr_reference.blueprint import canonical, sha, strict_json
from hu_cfr_reference.client import Client
from hu_cfr_reference.contracts import legal_action, safe_action, validate
from hu_cfr_reference.frozen import FILES
from lab.hu_pio_v1.harness import DECK, Rules, observation
from .accept import ROOT, read, require_released

BASELINE = 'hu-v2.2.2-experimental'
STYLE = 'independent-structured-style/1'
SEEDS = (6120201, 6120203, 6120207, 6120211, 6120213)


class Peer:
    """Lab-only parent for the untouched baseline worker and independent style worker."""
    def __init__(self, command, source):
        self.source, self.child = source, None
        self.queue = queue.Queue()
        self.child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL,
                                      env=dict(os.environ, PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1'),
                                      creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        child = self.child

        def reader():
            try:
                while True:
                    line = child.stdout.readline(65537)
                    if not line or len(line) > 65536 or not line.endswith(b'\n'):
                        raise ValueError('peer-frame-or-exit')
                    self.queue.put(strict_json(line))
            except Exception as error:
                self.queue.put(error)

        threading.Thread(target=reader, daemon=True).start()
        try:
            ready = self.receive(2)
            if ready.get('ready') is not True or ready.get('source') != source or ready.get('contract') != 'riverline-bot/2':
                raise ValueError('peer_ready_identity')
        except BaseException:
            self.close()
            raise

    def receive(self, timeout):
        value = self.queue.get(timeout=timeout)
        if isinstance(value, Exception):
            raise value
        return value

    def decide(self, request):
        validate(request)
        started = perf_counter()
        try:
            self.child.stdin.write(canonical(request) + b'\n')
            self.child.stdin.flush()
            frame = self.receive(request['budgetMs'] / 1000)
            if not frame.get('ok'):
                raise ValueError('peer-error')
            reply = frame['reply']
            if reply.get('source') != self.source or any(type(reply[k]) is not type(request[k]) or reply[k] != request[k]
                                                        for k in ('requestId', 'handId', 'revision', 'sequence')):
                raise ValueError('peer_stale_identity')
            legal_action(reply['action'], request)
            if (perf_counter() - started) * 1000 > request['budgetMs']:
                raise ValueError('peer-deadline')
            reply.setdefault('policy', {'origin': 'frozen-core', 'coreFallback': reply.get('fallback')})
            return reply
        except Exception as error:
            self.close()
            raise RuntimeError('peer failed; run is incomplete and must not drop this hand: ' + str(error)) from error

    def close(self):
        Client.close(self)


def prepare_baseline(output):
    output.mkdir(parents=True, exist_ok=False)
    source = read(ROOT / 'adapters/riverline/source.json')
    (output / 'hu_bot').mkdir()
    for name, digest in FILES.items():
        data = (ROOT / 'submission/hu_bot' / name).read_bytes()
        if sha(data) != digest:
            raise ValueError('baseline_core_changed')
        (output / 'hu_bot' / name).write_bytes(data)
    (output / 'manifest.json').write_bytes(canonical(source) + b'\n')
    return [sys.executable, '-B', '-u', str(ROOT / 'adapters/riverline/worker.py'), str(output)]


def statistics_for(deltas):
    if len(deltas) < 2 or any(not math.isfinite(v) for v in deltas):
        raise ValueError('paired_statistics_require_finite_samples')
    mean = statistics.fmean(deltas)
    margin = 1.96 * statistics.stdev(deltas) / math.sqrt(len(deltas))
    return {'pairedDeals': len(deltas), 'deltaBBper100': mean * 100,
            'normal95CI_BBper100': [(mean - margin) * 100, (mean + margin) * 100],
            'unit': 'one full shuffled deal, averaged over the two physical-seat rotations',
            'method': 'exploratory normal paired-deal CI; stateless fixed opponents; not exploitability or certification'}


def register(bundles_path, b1_path, product, window, output):
    require_released(window)
    b1, bundles = read(b1_path), read(bundles_path)
    if b1.get('status') != 'passed' or b1.get('stage') != 'B1':
        raise ValueError('B1_must_be_complete_before_B2')
    candidate = next(s for s in bundles['scenarios'] if s['scenarioId'] == 'old-limp')
    prior = next(s for s in b1['scenarios'] if s['id'] == candidate['blueprintId'])
    if prior['package']['manifestSha256'] != candidate['manifestSha256']:
        raise ValueError('pilot_candidate_must_be_B1_frozen_package')
    files = [ROOT / 'lab/hu_reference/pilot.py', ROOT / 'lab/hu_reference/style_worker.py',
             ROOT / 'adapters/riverline/worker.py', ROOT / 'adapters/riverline/source.json',
             Path(product) / 'engines/rules/helper.py']
    spec = {'contract': 'hu-reference-strength-pilot/1', 'candidate': candidate,
            'B1Receipt': str(Path(b1_path).resolve()), 'B1ReceiptSha256': sha(Path(b1_path).read_bytes()),
            'productRoot': str(Path(product).resolve()), 'window': str(Path(window).resolve()),
            'windowSha256': sha(Path(window).read_bytes()), 'seeds': list(SEEDS),
            'pairsPerSeed': 400, 'totalPairsPerOpponent': 2000, 'budgetMs': 100,
            'opponents': [BASELINE, STYLE], 'sourceCommit': subprocess.check_output(
                ['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
            'inputHashes': {str(p): sha(p.read_bytes()) for p in files},
            'frozenCoreHashes': FILES, 'handRule': 'HU100BB reset each hand, SB50/BB100, no ante/rake',
            'pairRule': 'same physical holes/button/deck for C and B0; swap hero seat; alternate variant order',
            'randomness': 'private policy seeds salted by provider; common opponent draws for identical public states',
            'incompleteRule': 'a crashed peer makes the run incomplete; never omit failed deals or add samples',
            'primary': 'per-opponent delta in BB/100 and paired-deal normal 95% interval',
            'stoppingRule': 'exactly registered count; no data-dependent extension or strategy changes',
            'strengthVerified': False}
    output = Path(output)
    with output.open('xb') as stream:
        stream.write(canonical(spec) + b'\n')
    return spec


def play_deal(rules, players, deck, dealer, hand_key, seed):
    actions, counts = [], {}
    for _ in range(200):
        view = rules.replay(deck, actions, dealer=dealer)
        if view['complete']:
            return view['payoffs'], counts
        request = observation(view, dealer=dealer, hand_key=hand_key, session_key=hand_key,
                              seed=seed, budget=100)
        reply = players[view['actor']].decide(request)
        legal_action(reply['action'], request)
        source = reply['source']
        counter = counts.setdefault(source, Counter())
        counter['allDecisions'] += 1
        counter['preflopDecisions'] += request['street'] == 0
        counter['overlayDecisions'] += reply.get('policy', {}).get('origin') == 'cfr-preflop'
        if reply.get('fallback'):
            counter['fallback:' + reply['fallback']] += 1
        if reply.get('policy', {}).get('coreFallback'):
            counter['coreFallback:' + reply['policy']['coreFallback']] += 1
        actions.append({'actor': view['actor'], **reply['action']})
    raise ValueError('pilot_hand_action_limit')


def run(spec_path, output):
    spec = read(spec_path)
    require_released(spec['window'])
    if (spec['seeds'] != list(SEEDS) or spec['pairsPerSeed'] != 400 or spec['totalPairsPerOpponent'] != 2000
            or spec['budgetMs'] != 100 or spec['opponents'] != [BASELINE, STYLE]):
        raise ValueError('pilot_registration_changed')
    for path, digest in spec['inputHashes'].items():
        if sha(Path(path).read_bytes()) != digest:
            raise ValueError('pilot_code_or_rules_changed')
    if sha(Path(spec['B1Receipt']).read_bytes()) != spec['B1ReceiptSha256']:
        raise ValueError('pilot_B1_identity_changed')
    if sha(Path(spec['window']).read_bytes()) != spec['windowSha256']:
        raise ValueError('pilot_compute_window_changed')
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    started = perf_counter()
    receipt = {'stage': 'B2', 'status': 'running', 'specSha256': sha(Path(spec_path).read_bytes()),
               'sourceCommit': spec['sourceCommit'], 'opponents': [], 'strengthVerified': False,
               'scope': 'single preflop overlay pilot; no training on this evaluation set'}
    candidate = baseline = opponent = rules = None
    try:
        command = prepare_baseline(output / 'baseline-package')
        rules = Rules(spec['productRoot'])
        candidate = Client(spec['candidate']['path'], spec['candidate']['manifestSha256'])
        baseline = Peer(command, BASELINE)
        for opponent_id in spec['opponents']:
            opponent = Peer(command if opponent_id == BASELINE else
                            [sys.executable, '-B', '-u', '-m', 'lab.hu_reference.style_worker'], opponent_id)
            rows, totals = [], {}
            receipt['opponents'].append({'id': opponent_id, 'status': 'running'})
            row = receipt['opponents'][-1]
            for seed in spec['seeds']:
                rng = random.Random(seed)
                for index in range(spec['pairsPerSeed']):
                    deck = rng.sample(list(DECK), 52)
                    dealer = index % 2
                    values = {'C': [], 'B0': []}
                    order = ('C', 'B0') if index % 2 == 0 else ('B0', 'C')
                    for hero in (0, 1):
                        key = f'B2-{opponent_id}-{seed}-{index}-hero{hero}'
                        for variant in order:
                            players = [opponent, opponent]
                            players[hero] = candidate if variant == 'C' else baseline
                            payoffs, counts = play_deal(rules, players, deck, dealer, key, f'B2-private-{seed}-{index}')
                            values[variant].append(payoffs[hero] / 100)
                            for source, counter in counts.items():
                                totals.setdefault(source, Counter()).update(counter)
                    delta = (sum(values['C']) - sum(values['B0'])) / 2
                    rows.append({'seed': seed, 'index': index, 'C_netBB': values['C'],
                                 'B0_netBB': values['B0'], 'pairedDeltaBB': delta})
                    if (index + 1) % 100 == 0:
                        print(json.dumps({'opponent': opponent_id, 'seed': seed,
                                          'completedPairs': len(rows)}), flush=True)
            row.update(status='complete', **statistics_for([r['pairedDeltaBB'] for r in rows]),
                       perSeed=[{'seed': seed, **statistics_for([r['pairedDeltaBB'] for r in rows if r['seed'] == seed])}
                                for seed in spec['seeds']],
                       decisionCounts={source: dict(c) for source, c in totals.items()},
                       actualHands=len(rows) * 4)
            (output / f'opponent-{len(receipt["opponents"])}-pairs.json').write_bytes(canonical(rows) + b'\n')
            opponent.close()
            opponent = None
        receipt['status'] = 'complete'
    except Exception as error:
        receipt.update(status='incomplete', error=f'{type(error).__name__}: {error}')
    finally:
        for client in (candidate, baseline, opponent):
            if client:
                client.close()
        if rules:
            rules.close()
        receipt['elapsedSeconds'] = perf_counter() - started
        (output / 'B2-receipt.json').write_bytes(canonical(receipt) + b'\n')
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest='op', required=True)
    register_parser = subs.add_parser('register')
    register_parser.add_argument('--bundles', type=Path, required=True)
    register_parser.add_argument('--B1', type=Path, required=True)
    register_parser.add_argument('--product', type=Path, required=True)
    register_parser.add_argument('--window', type=Path, required=True)
    register_parser.add_argument('--output', type=Path, required=True)
    run_parser = subs.add_parser('run')
    run_parser.add_argument('--spec', type=Path, required=True)
    run_parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.op == 'register':
        result = register(args.bundles, args.B1, args.product, args.window, args.output)
        print(json.dumps({'registered': str(args.output), 'seeds': result['seeds'], 'pairsPerOpponent': 2000}))
    else:
        result = run(args.spec, args.output)
        print(json.dumps({'status': result['status'], 'output': str(args.output)}))
        raise SystemExit(0 if result['status'] == 'complete' else 1)


if __name__ == '__main__':
    main()
