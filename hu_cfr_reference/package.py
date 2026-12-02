"""Integrity-checked local package, containing no CFR, network or business storage."""
from pathlib import Path
from time import perf_counter

from . import PROVIDER
from .blueprint import SCHEMA_SHA, load_blueprint, sha, strict_json
from .frozen import FrozenCore
from .memory import working_set
from .runtime import Runtime


def load_package(directory, manifest_sha, *, allow_synthetic=False):
    started = perf_counter()
    directory = Path(directory).resolve()
    data = (directory / 'manifest.json').read_bytes()
    if len(data) > 65536 or sha(data) != manifest_sha:
        raise ValueError('package_manifest_hash')
    manifest = strict_json(data)
    if manifest['contract'] != 'riverline-hu-reference-package/1' or manifest['provider'] != PROVIDER:
        raise ValueError('package_provider_or_contract')
    if manifest['schemaSha256'] != SCHEMA_SHA or (manifest['testOnly'] and not allow_synthetic):
        raise ValueError('package_schema_or_synthetic')
    if (not isinstance(manifest['files'], dict) or not 1 <= len(manifest['files']) <= 64
            or {p.relative_to(directory).as_posix() for p in directory.rglob('*') if p.is_file()}
            != set(manifest['files']) | {'manifest.json'}
            or any(p.is_symlink() for p in directory.rglob('*'))):
        raise ValueError('package_file_set')
    for relative, digest in manifest['files'].items():
        path = directory / relative
        if (not path.resolve().is_relative_to(directory) or path.is_symlink()
                or path.suffix not in ('.py', '.json') or sha(path.read_bytes()) != digest):
            raise ValueError('package_file_integrity: ' + relative)
    core = FrozenCore(directory / 'core')
    before = working_set()
    reference = manifest['blueprint']
    blueprint = load_blueprint(directory / 'blueprint.json', reference['sha256'],
                               directory / 'schema.json', reference['treeHash'],
                               allow_synthetic=allow_synthetic)
    if blueprint.id != reference['id'] or blueprint.synthetic != manifest['testOnly']:
        raise ValueError('scenario_identity_mismatch')
    after = working_set()
    extra = None if before['rssBytes'] is None else max(0, after['rssBytes'] - before['rssBytes'])
    return Runtime(blueprint, core), manifest, {
        'loadMs': (perf_counter() - started) * 1000, 'beforeBlueprint': before,
        'afterBlueprint': after, 'additionalBlueprintRssBytes': extra}
