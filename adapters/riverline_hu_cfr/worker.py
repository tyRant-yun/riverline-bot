"""Independent hu-cfr-reference/0.1 JSONL worker; only precompiled package reads."""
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
parser.add_argument('--test-synthetic', action='store_true', help='Explicit isolated tests only')
parser.add_argument('--query', action='store_true', help='Offline public-prefix/source/Bot range API')
args = parser.parse_args()
root = args.package.resolve()
manifest_bytes = (root / 'manifest.json').read_bytes()
if hashlib.sha256(manifest_bytes).hexdigest() != args.manifest_sha256:
    raise ValueError('package_manifest_hash')
manifest = json.loads(manifest_bytes)
if ({p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()}
        != set(manifest['files']) | {'manifest.json'} or any(p.is_symlink() for p in root.rglob('*'))):
    raise ValueError('package_file_set')
for relative, digest in manifest['files'].items():
    path = root / relative
    if not path.resolve().is_relative_to(root) or path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError('package_file_integrity')
sys.path.insert(0, str(root))
from hu_cfr_reference import PROVIDER
from hu_cfr_reference.blueprint import strict_json
from hu_cfr_reference.package import load_package

runtime, manifest, metrics = load_package(root, args.manifest_sha256, allow_synthetic=args.test_synthetic)
print(json.dumps({'ready': True, 'contract': 'riverline-bot/2', 'source': PROVIDER,
                  'pid': os.getpid(),
                  'scenarioId': runtime.blueprint.id, 'treeHash': runtime.blueprint.tree_hash,
                  'sourceSha256': runtime.blueprint.source['sha256'],
                  'blueprintSha256': runtime.blueprint.file_sha, 'testOnly': runtime.blueprint.synthetic,
                  'metrics': metrics}, separators=(',', ':')), flush=True)
try:
    for line in sys.stdin:
        request = {}
        try:
            if len(line.encode('utf-8')) > 65536:
                raise ValueError('request_frame_limit')
            request = strict_json(line)
            if args.query:
                if request.keys() == {'op', 'path'} and request['op'] == 'source-prefix':
                    reply = runtime.blueprint.public_prefix(request['path'])
                elif request.keys() == {'op', 'observations', 'board'} and request['op'] == 'bot-ranges':
                    reply = runtime.bot_ranges(request['observations'], request['board'])
                else:
                    raise ValueError('strict_query_fields')
                print(json.dumps({'ok': True, 'result': reply}, separators=(',', ':')), flush=True)
            else:
                reply = runtime.decide(request)
                print(json.dumps({'ok': True, 'reply': reply}, separators=(',', ':')), flush=True)
        except Exception as error:
            print(json.dumps({'ok': False, 'requestId': request.get('requestId') if isinstance(request, dict) else None,
                              'error': str(error)[:240]}, separators=(',', ':')), flush=True)
finally:
    runtime.core.close()
