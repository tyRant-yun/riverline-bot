"""Compile one published preflop blueprint into a standalone local worker package."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess

from hu_cfr_reference import PROVIDER, VERSION
from hu_cfr_reference.blueprint import SCHEMA_SHA, canonical, load_blueprint, sha, strict_json
from hu_cfr_reference.frozen import FILES

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / 'contracts/hu-reference/hu-blueprint-v1.schema.json'


def build_package(blueprint_path, expected_sha, expected_tree, output, *, synthetic=False):
    blueprint_path, output = Path(blueprint_path), Path(output).resolve()
    blueprint = load_blueprint(blueprint_path, expected_sha, SCHEMA, expected_tree,
                               allow_synthetic=synthetic)
    output.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(blueprint_path, output / 'blueprint.json')
    shutil.copyfile(SCHEMA, output / 'schema.json')
    shutil.copyfile(ROOT / 'adapters/riverline_hu_cfr/worker.py', output / 'worker.py')
    (output / 'hu_cfr_reference').mkdir()
    for path in sorted((ROOT / 'hu_cfr_reference').glob('*.py')):
        shutil.copyfile(path, output / 'hu_cfr_reference' / path.name)
    (output / 'core').mkdir()
    for name, digest in FILES.items():
        data = (ROOT / 'submission/hu_bot' / name).read_bytes()
        if sha(data) != digest:
            raise ValueError('frozen_source_changed')
        (output / 'core' / name).write_bytes(data)
    files = {p.relative_to(output).as_posix(): sha(p.read_bytes())
             for p in sorted(output.rglob('*')) if p.is_file()}
    manifest = {'contract': 'riverline-hu-reference-package/1', 'provider': PROVIDER, 'version': VERSION,
                'sourceCommit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
                'schemaSha256': SCHEMA_SHA, 'testOnly': blueprint.synthetic,
                'blueprint': {'id': blueprint.id, 'sha256': expected_sha,
                              'treeHash': expected_tree, 'sourceSha256': blueprint.source['sha256']},
                'files': files, 'strategyStatus': 'experimental-source-preflop-overlay',
                'strengthVerified': False}
    data = canonical(manifest) + b'\n'
    (output / 'manifest.json').write_bytes(data)
    return {'path': str(output), 'manifestSha256': sha(data), 'blueprintId': blueprint.id,
            'blueprintSha256': expected_sha, 'treeHash': expected_tree,
            'sourceSha256': blueprint.source['sha256'], 'testOnly': blueprint.synthetic}


def build_handoff(handoff_path, output):
    handoff_path = Path(handoff_path).resolve()
    data = handoff_path.read_bytes()
    handoff = strict_json(data)
    if (handoff.get('status') != 'complete' or handoff.get('contract') != 'riverline-hu-blueprint-handoff/1'
            or handoff.get('schemaSha256') != SCHEMA_SHA or len(handoff.get('blueprints', [])) != 2
            or {e['id'] for e in handoff['blueprints']} != {'old-limp', 'new-no-rake'}):
        raise ValueError('complete_two_scenario_handoff_required')
    acceptance = Path(handoff['acceptancePath'])
    if not acceptance.is_absolute() or sha(acceptance.read_bytes()) != handoff['acceptanceSha256']:
        raise ValueError('handoff_acceptance_identity')
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    scenarios = []
    for entry in handoff['blueprints']:
        path = Path(entry['path'])
        if not path.is_absolute() or entry.get('status') != 'complete' or entry.get('sourceKind') != 'cfr-candidate':
            raise ValueError('published_real_absolute_blueprint_required')
        bundle = build_package(path, entry['sha256'], entry['treeHash'], output / entry['id'])
        if bundle['sourceSha256'] != entry['sourceSha256']:
            raise ValueError('handoff_source_identity')
        bundle['scenarioId'] = entry['id']
        scenarios.append(bundle)
    result = {'contract': 'riverline-hu-reference-input/1', 'schemaSha256': SCHEMA_SHA,
              'handoffPath': str(handoff_path), 'handoffSha256': sha(data),
              'defaultScenario': 'old-limp', 'scenarios': scenarios}
    (output / 'bundles.json').write_bytes(canonical(result) + b'\n')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--blueprint', type=Path)
    source.add_argument('--handoff', type=Path)
    parser.add_argument('--sha256')
    parser.add_argument('--tree-hash')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--test-synthetic', action='store_true')
    args = parser.parse_args()
    if args.handoff:
        if args.test_synthetic:
            parser.error('real handoff cannot enable synthetic fixtures')
        result = build_handoff(args.handoff, args.output)
    else:
        if args.sha256 is None or args.tree_hash is None:
            parser.error('--blueprint requires --sha256 and --tree-hash')
        result = build_package(args.blueprint, args.sha256, args.tree_hash, args.output,
                               synthetic=args.test_synthetic)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
