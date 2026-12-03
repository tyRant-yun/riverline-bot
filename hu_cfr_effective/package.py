"""Wrapper package with an exact, immutable 0.1 child package."""
from pathlib import Path
from time import perf_counter

from hu_cfr_reference.blueprint import sha, strict_json
from hu_cfr_reference.package import load_package as load_base
from . import BASE_PROVIDER, PROVIDER
from .runtime import Runtime
from .base_runtime import Runtime as BaseRuntime
from .frozen import FrozenCore


def verify(directory, digest):
    root = Path(directory).resolve()
    raw = (root / 'manifest.json').read_bytes()
    if len(raw) > 65536 or sha(raw) != digest:
        raise ValueError('guard-manifest-hash')
    manifest = strict_json(raw)
    if (manifest.get('contract') != 'riverline-hu-effective-package/1' or manifest.get('provider') != PROVIDER
            or manifest.get('parentProvider') != 'hu-cfr-reference/0.3'
            or manifest.get('parentSourceCommit') != 'dc6f21dc2ece24bd5a8a7fdd84166063f389a42e'
            or manifest.get('baseProvider') != BASE_PROVIDER or manifest.get('testOnly') is not False
            or manifest.get('rules') != {'players': 2, 'minBigBlind': 2, 'maxBigBlind': 20000, 'smallBlindRatio': 0.5, 'rake': 'zero', 'ante': 0}):
        raise ValueError('guard-package-contract')
    paths = list(root.rglob('*'))
    if (len(manifest['files']) > 128 or any(p.is_symlink() for p in paths)
            or {p.relative_to(root).as_posix() for p in paths if p.is_file()} != set(manifest['files']) | {'manifest.json'}):
        raise ValueError('guard-file-set')
    for relative, expected in manifest['files'].items():
        path = root / relative
        if (not path.resolve().is_relative_to(root) or path.suffix not in ('.py', '.json')
                or sha(path.read_bytes()) != expected):
            raise ValueError('guard-file-integrity')
    if sha((root / 'base/manifest.json').read_bytes()) != manifest['baseManifestSha256']:
        raise ValueError('guard-base-identity')
    return manifest


def load_package(directory, digest):
    started = perf_counter()
    manifest = verify(directory, digest)
    base, _, metrics = load_base(Path(directory) / 'base', manifest['baseManifestSha256'])
    if (manifest['blueprint'] != {'id': base.blueprint.id, 'sha256': base.blueprint.file_sha,
                                 'sourceSha256': base.blueprint.source['sha256'], 'treeHash': base.blueprint.tree_hash}
            or base.blueprint.synthetic):
        base.core.close()
        raise ValueError('guard-base-blueprint')
    metrics['wrapperLoadMs'] = (perf_counter() - started) * 1000
    base.core.close()
    core = FrozenCore(Path(directory) / 'base/core')
    return Runtime(BaseRuntime(base.blueprint, core)), manifest, metrics
