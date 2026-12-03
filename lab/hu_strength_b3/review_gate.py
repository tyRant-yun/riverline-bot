"""Public-prefix replay checks for the guard probability/range worker interface."""
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys

from hu_cfr_reference.blueprint import canonical, sha
from hu_cfr_reference.package import load_package
from lab.hu_pio_v1.harness import Rules, observation
from lab.hu_reference.accept import require_released
from .accept_guard import oracle_at
from .experiment import read


def run(bundle_path, oracle_path, window, product, output):
    require_released(window)
    bundle = read(bundle_path)
    out = Path(output); out.mkdir(parents=True, exist_ok=False)
    handoff, cases = oracle_at(oracle_path)
    receipt = read(handoff['receiptPath'])
    ref = receipt['evidence']['proofs.json']
    if sha(Path(ref['path']).read_bytes()) != ref['sha256']:
        raise ValueError('offline-proof-file-identity')
    proof = read(ref['path'])['cases']['public-royal']['rulesRequest']
    royal = next(c['input'] for c in cases if c['id'] == 'public-royal')
    rules = Rules(product)
    entries = []
    try:
        for index in range(len(proof['actions']) + 1):
            view = rules.replay(proof['deck'], proof['actions'][:index], dealer=royal['dealerSeat'])
            request = observation(view, dealer=royal['dealerSeat'], hand_key='B3B-public-review-royal',
                                  session_key='B3B-public-review-royal', seed='B3B-review', budget=100)
            request.pop('ownCards')
            chosen = {k: v for k, v in proof['actions'][index].items() if k != 'actor'} if index < len(proof['actions']) else {'kind': 'call'}
            entries.append({'request': request, 'action': chosen})
    finally:
        rules.close()
    public_query = {'op': 'bot-ranges', 'observations': entries, 'board': royal['board']}
    if 'ownCards' in canonical(public_query).decode():
        raise ValueError('real-private-cards-in-review-query')
    queries = [public_query, {'op': 'probabilities', 'request': royal},
               {'op': 'bot-ranges', 'observations': [{**entries[-1], 'guardExecution': {'status': 'deadline'}}], 'board': royal['board']}]
    command = [sys.executable, '-B', '-u', str(Path(bundle['path']) / 'worker.py'), '--package', bundle['path'],
               '--manifest-sha256', bundle['manifestSha256'], '--query']
    process = subprocess.run(command, input=b''.join(canonical(q) + b'\n' for q in queries),
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60,
                             env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1'),
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if process.returncode:
        raise ValueError('review-worker-failed:' + process.stderr.decode()[:200])
    frames = [json.loads(line) for line in process.stdout.splitlines()]
    if len(frames) != 4 or any(f.get('ok') is not True for f in frames[1:]):
        raise ValueError('review-worker-frame-error:' + str(frames)[:200])
    new = frames[1]['result']
    base, _, _ = load_package(Path(bundle['path']) / 'base', bundle['baseManifestSha256'])
    try:
        old = base.bot_ranges(entries, royal['board'])
    finally:
        base.core.close()
    (out / 'diagnostic.json').write_bytes(canonical({'frames': frames, 'base': old}) + b'\n')
    # The forced royal-board bet itself has zero mass under both Bot seats. Preserve zero reach.
    # The responding SB's conditional call factor must nevertheless reflect the new guard.
    if (new['provider'] != 'hu-cfr-reference/0.2' or new['status'] != 'zero-reach' or old['status'] != 'zero-reach'
            or new['conditionedOnRealPrivateCards'] is not False or not new['includesTerminalGuard']
            or not new['privateRandomnessIntegrated'] or not new['includesFrozenContinuation']
            or any(old['factorsBB_SB'][1]) or not any(new['factorsBB_SB'][1])
            or any(new['factorsBB_SB'][0])):
        raise ValueError('review-guard-range-not-reflected')
    if frames[2]['result']['distribution'] != [[{'kind': 'call'}, 1.0]] or frames[3]['result']['status'] != 'unavailable':
        raise ValueError('review-probability-or-fault-gate')
    (out / 'public-prefix-query.json').write_bytes(canonical(public_query) + b'\n')
    (out / 'guard-ranges.json').write_bytes(canonical(new) + b'\n')
    result = {'stage': 'B3B-review-interface', 'status': 'passed', 'packageManifestSha256': bundle['manifestSha256'],
              'prefixDecisions': len(entries), 'realPrivateCardsInRangeQuery': False, 'baseRangeStatus': old['status'],
              'guardRangeStatus': new['status'], 'livePolicy': frames[2]['result'],
              'reachability': 'forced opposing royal-board raise has zero Bot mass; retain zero-reach, while SB call factors change',
              'positiveFactorsBB_SB': [sum(v > 0 for v in f) for f in new['factorsBB_SB']],
              'observedIncompleteGuard': frames[3]['result'], 'strengthVerified': False}
    (out / 'receipt.json').write_bytes(canonical(result) + b'\n')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('bundle', 'oracle', 'window', 'product', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.bundle, args.oracle, args.window, args.product, args.output)))
