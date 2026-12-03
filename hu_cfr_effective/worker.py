"""Standalone 0.2 wrapper. Verify every local byte before importing package code."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--package', type=Path, required=True)
parser.add_argument('--manifest-sha256', required=True)
parser.add_argument('--query', action='store_true')
args = parser.parse_args()
root = args.package.resolve()
raw = (root / 'manifest.json').read_bytes()
if len(raw) > 65536 or hashlib.sha256(raw).hexdigest() != args.manifest_sha256:
    raise ValueError('guard-manifest-hash')
manifest = json.loads(raw)
if ({p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()} != set(manifest['files']) | {'manifest.json'}
        or any(p.is_symlink() for p in root.rglob('*'))):
    raise ValueError('guard-file-set')
for relative, digest in manifest['files'].items():
    path = root / relative
    if not path.resolve().is_relative_to(root) or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError('guard-file-integrity')
sys.path[:0] = [str(root), str(root / 'base')]
from hu_cfr_effective import BASE_PROVIDER, PROVIDER
from hu_cfr_effective.package import load_package
from hu_cfr_reference.blueprint import strict_json

runtime, manifest, metrics = load_package(root, args.manifest_sha256)
print(json.dumps({'ready': True, 'source': PROVIDER, 'baseProvider': BASE_PROVIDER, 'contract': 'riverline-bot/2',
    'pid': os.getpid(), 'scenarioId': runtime.blueprint.id, 'treeHash': runtime.blueprint.tree_hash,
    'sourceSha256': runtime.blueprint.source['sha256'], 'blueprintSha256': runtime.blueprint.file_sha,
    'testOnly': False, 'metrics': metrics}, separators=(',', ':')), flush=True)
try:
    while True:
        line = sys.stdin.buffer.readline(65537)
        if not line:
            break
        request = {}
        try:
            if len(line) > 65536 or not line.endswith(b'\n'):
                raise ValueError('request-frame-limit')
            request = strict_json(line)
            if args.query:
                if request.keys() == {'op', 'request'} and request['op'] == 'probabilities':
                    dist, reason, sequence, origin = runtime.probabilities(request['request'])
                    reply = {'distribution': dist, 'reason': reason, 'sequence': sequence, 'origin': origin, 'provider': PROVIDER}
                elif request.keys() in ({'op', 'observations', 'board'}, {'op', 'observations', 'board', 'applySeats'}) and request['op'] == 'bot-ranges':
                    reply = runtime.bot_ranges(request['observations'], request['board'], apply_seats=request.get('applySeats'))
                elif request.keys() == {'op', 'path'} and request['op'] == 'source-prefix':
                    reply = runtime.blueprint.public_prefix(request['path'])
                elif request == {'op': 'cache-stats'}:
                    reply = runtime.guard.stats()
                else:
                    raise ValueError('strict-query-fields')
                print(json.dumps({'ok': True, 'result': reply}, separators=(',', ':')), flush=True)
            else:
                print(json.dumps({'ok': True, 'reply': runtime.decide(request)}, separators=(',', ':')), flush=True)
        except Exception as error:
            print(json.dumps({'ok': False, 'error': str(error)[:240]}, separators=(',', ':')), flush=True)
finally:
    runtime.core.close()
