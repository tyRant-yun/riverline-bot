"""Copy an immutable 0.1 package under base/ and add the independent 0.2 wrapper."""
import argparse
from pathlib import Path
import shutil
import subprocess

from hu_cfr_effective import BASE_PROVIDER, PROVIDER
from hu_cfr_reference.blueprint import canonical, sha
from hu_cfr_reference.package import load_package

ROOT = Path(__file__).resolve().parents[1]


def build(base_path, base_sha, output):
    base, manifest, _ = load_package(base_path, base_sha)
    base.core.close()
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    shutil.copytree(base_path, output / 'base')
    shutil.copyfile(ROOT / 'hu_cfr_effective/worker.py', output / 'worker.py')
    (output / 'hu_cfr_effective').mkdir()
    for p in (ROOT / 'hu_cfr_effective').glob('*.py'):
        shutil.copyfile(p, output / 'hu_cfr_effective' / p.name)
    wrapper = {'contract': 'riverline-hu-effective-package/1', 'provider': PROVIDER, 'baseProvider': BASE_PROVIDER,
        'parentProvider': 'hu-cfr-reference/0.3', 'parentSourceCommit': 'dc6f21dc2ece24bd5a8a7fdd84166063f389a42e',
        'baseManifestSha256': base_sha, 'blueprint': manifest['blueprint'], 'testOnly': False,
        'rules': {'players': 2, 'minBigBlind': 2, 'maxBigBlind': 20000, 'smallBlindRatio': 0.5, 'rake': 'zero', 'ante': 0},
        'sourceCommit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
        'files': {p.relative_to(output).as_posix(): sha(p.read_bytes()) for p in sorted(output.rglob('*')) if p.is_file()},
        'strategyStatus': 'experimental-exact-preflop-and-frozen-HU-SNG-continuation', 'strengthVerified': False}
    raw = canonical(wrapper) + b'\n'
    (output / 'manifest.json').write_bytes(raw)
    bundle = {'path': str(output), 'manifestSha256': sha(raw), 'scenarioId': manifest['blueprint']['id'],
              'baseManifestSha256': base_sha, 'provider': PROVIDER, 'blueprintId': manifest['blueprint']['id']}
    (output.parent / (output.name + '-bundle.json')).write_bytes(canonical(bundle) + b'\n')
    return bundle


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', type=Path, required=True)
    parser.add_argument('--base-sha', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print(build(args.base, args.base_sha, args.output))
