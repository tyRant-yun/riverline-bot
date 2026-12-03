"""Verify sealed B3 results from raw pairs; no additional games or sampling."""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys

from hu_cfr_guard.client import GuardClient
from hu_cfr_guard.package import verify
from hu_cfr_reference.blueprint import canonical, sha
from hu_cfr_reference.client import Client
from hu_cfr_reference.package import load_package
from lab.hu_pio_v1.harness import Rules
from lab.hu_reference.accept import node_request, require_released
from lab.hu_reference.pilot import statistics_for
from .experiment import ROOT, plan_at, read


def run(root, product, window):
    root = Path(root)
    require_released(window)
    verified = []
    for phase in ('A', 'B'):
        registration = read(root / f'B3{phase}-registration-v1.json')
        plan = plan_at(registration['planPath'])
        receipt = read(root / f'B3{phase}-run-v1/receipt.json')
        if receipt['status'] != 'complete' or receipt['registrationSha256'] != sha((root / f'B3{phase}-registration-v1.json').read_bytes()):
            raise ValueError('run-registration')
        if registration['experiment'] != plan['experiments'][0 if phase == 'A' else 1]:
            raise ValueError('plan-drift')
        for name, digest in registration['inputHashes'].items():
            path = Path(name)
            if path.is_relative_to(ROOT):
                relative = path.relative_to(ROOT).as_posix()
                raw = subprocess.check_output(['git', 'show', registration['sourceCommit'] + ':' + relative], cwd=ROOT)
            else:
                raw = path.read_bytes()
            if sha(raw) != digest:
                raise ValueError('registered-source-commit-or-rules-identity')
        for i, row in enumerate(receipt['opponents'], 1):
            pairs = read(root / f'B3{phase}-run-v1/opponent-{i}-pairs.json')
            seeds = Counter(p['seed'] for p in pairs)
            if (len(pairs) != 1000 or seeds != Counter({s: 200 for s in registration['experiment']['seeds']})
                    or len({(p['seed'], p['index']) for p in pairs}) != 1000):
                raise ValueError('fixed-count-or-unique-pair')
            arm_ids = [a['armId'] for a in registration['arms']]
            for p in pairs:
                if set(p['armNetBB']) != set(arm_ids) or any(len(v) != 2 for v in p['armNetBB'].values()):
                    raise ValueError('arm-or-seat-count')
                expected = (sum(p['armNetBB'][arm_ids[1]])-sum(p['armNetBB'][arm_ids[0]]))/2
                if abs(expected-p['pairedDeltaBB']) > 1e-12:
                    raise ValueError('pair-delta')
            stats = statistics_for([p['pairedDeltaBB'] for p in pairs])
            if any(abs(a-b) > 1e-10 for a, b in zip(stats['normal95CI_BBper100'], row['normal95CI_BBper100'])):
                raise ValueError('reported-ci')
            if abs(stats['deltaBBper100']-row['deltaBBper100']) > 1e-10:
                raise ValueError('reported-mean')
            if row['actualHands'] != 4000 or row['pairedDeals'] != 1000:
                raise ValueError('reported-count')
            if phase == 'B' and (row['firstDivergences'] or any(p['pairedDeltaBB'] != 0 for p in pairs)):
                raise ValueError('unexpected-nonzero-B-summary')
            verified.append({'phase': phase, 'opponent': row['id'], 'hands': 4000, **stats})
    bundle = read(root / 'package-0.2-old-limp-v1-bundle.json')
    manifest = verify(bundle['path'], bundle['manifestSha256'])
    original = read(root / 'B3B-registration-v1.json')['arms'][0]
    base_path = Path(bundle['path']) / 'base'
    for p in Path(original['path']).rglob('*'):
        if p.is_file() and p.read_bytes() != (base_path / p.relative_to(original['path'])).read_bytes():
            raise ValueError('base-package-byte-drift')
    runtime, _, _ = load_package(base_path, bundle['baseManifestSha256'])
    rules = Rules(product)
    base = guarded = None
    try:
        base = Client(base_path, bundle['baseManifestSha256'])
        guarded = GuardClient(bundle['path'], bundle['manifestSha256'])
        r = node_request(rules, runtime.blueprint.nodes[()], 0, hand_key='B3B-outside-guard-restart')
        r['ownCards'] = ['As', 'Kd']
        checked = []
        for seed in ('B3-retry-control-1', 'B3-retry-control-2', 'B3-retry-control-3'):
            r['seed'] = seed
            expected = base.decide(r)['action']
            for _ in range(2):
                if guarded.decide(r)['action'] != expected:
                    raise ValueError('preflop-retry-parity')
            guarded.close(); guarded.start()
            if guarded.decide(r)['action'] != expected:
                raise ValueError('preflop-restart-parity')
            checked.append({'seed': seed, 'action': expected, 'coldStartMs': guarded.cold_ms})
        r['expected'] = {'overrideBaseFold': True}
        cmd = [sys.executable, '-B', '-u', str(Path(bundle['path']) / 'worker.py'),
               '--package', bundle['path'], '--manifest-sha256', bundle['manifestSha256']]
        child = subprocess.run(cmd, input=canonical(r)+b'\n', stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=3,
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        frames = [json.loads(x) for x in child.stdout.splitlines()]
        if child.returncode or len(frames) != 2 or frames[1].get('ok') is not False:
            raise ValueError('raw-worker-private-field-not-rejected')
    finally:
        runtime.core.close(); rules.close()
        for c in (base, guarded):
            if c is not None: c.close()
    result = {'status': 'passed', 'stage': 'B3-sealed-evidence-verification', 'verified': verified,
              'actualHandsTotal': sum(r['hands'] for r in verified), 'basePackageExactCopy': True,
              'outsideGuardRetryRestart': checked, 'rawWorkerExpectedFieldRejected': True,
              'packageManifestSha256': bundle['manifestSha256'], 'strengthVerified': False}
    with (root / 'verification-v1.json').open('xb') as stream:
        stream.write(canonical(result)+b'\n')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('root', 'product', 'window'):
        parser.add_argument('--'+key, type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.root, args.product, args.window)))
