"""Load unchanged release bytes in an isolated namespace; never patch the core."""
import importlib
import importlib.util
from importlib.metadata import version
from pathlib import Path
import sys

from hu_cfr_reference.blueprint import sha
from .contracts import legal_action
from .observation import effective_observation

FILES = {
    '__init__.py': 'c9288bec7aa8b82815063377875054a8f5f7763410f06ad2e9cad399a6bc80e4',
    'poker.py': 'f7552b3e2120a9036a84971badaed35b09f2f4c18d5ce4899629996f12e2ea04',
    'v2_contracts.py': '0d332b538df482610b4683c799c6c6a4fc3bfa3888ec10c423309d3fb370bbcf',
    'v2_policy.py': 'b4a03e788a33b3e234513ddfa30eb87ea0e194979f68e40b058236da21043bac',
    'v2_runtime.py': '1d09cf36483c2e33a831099fbc585edab7b62836fd29640b605f3b824f3957c2',
}


class FrozenCore:
    def __init__(self, directory):
        directory = Path(directory).resolve()
        if version('chipzen-bot') != '0.4.0':
            raise ValueError('frozen_SDK_version')
        for name, digest in FILES.items():
            path = directory / name
            if path.is_symlink() or sha(path.read_bytes()) != digest:
                raise ValueError('frozen_core_hash: ' + name)
        if set(p.name for p in directory.iterdir()) != set(FILES):
            raise ValueError('frozen_core_extra_files')
        sys.dont_write_bytecode = True
        alias = '_hu_cfr_frozen_' + sha(str(directory).encode())[:16]
        if alias not in sys.modules:
            spec = importlib.util.spec_from_file_location(alias, directory / '__init__.py',
                                                         submodule_search_locations=[str(directory)])
            module = importlib.util.module_from_spec(spec)
            sys.modules[alias] = module
            spec.loader.exec_module(module)
        self.contracts = importlib.import_module(alias + '.v2_contracts')
        self.policy = importlib.import_module(alias + '.v2_policy')
        self.runtime_type = importlib.import_module(alias + '.v2_runtime').V2Runtime
        self.instances = {}

    @staticmethod
    def normalize(action, request):
        raw = action.to_dict()
        kind = raw['action']
        if kind == 'all_in':
            kind = 'raise'
            raw['amount'] = next(a['max'] for a in request['legal'] if a['kind'] == 'raise')
        return legal_action({'kind': kind, **({'amount': raw['amount']} if kind == 'raise' else {})}, request)

    def probabilities(self, request):
        raw, _ = effective_observation(request)
        snapshot = self.contracts.capture(raw, request['bigBlind'], request['startingStacks'])
        decision, _ = self.policy.choose(snapshot)
        action, fallback = self.policy.legalize(snapshot, decision)
        return [(self.normalize(action, request), 1.0)], fallback

    def decide(self, request):
        key = request['sessionId'], request['playerId'], request['bigBlind']
        if key not in self.instances:
            if len(self.instances) >= 12:
                _, old = self.instances.popitem()
                old._policy_executor.shutdown(wait=False, cancel_futures=True)
            runtime = self.runtime_type()
            runtime.reset(request['sessionId'], request['bigBlind'], 2 * request['budgetMs'])
            self.instances[key] = runtime
        runtime = self.instances[key]
        runtime.timeout_ms = 2 * request['budgetMs']
        runtime.set_hand_start_stacks(request['handIndex'], request['startingStacks'])
        runtime.hand_start_stacks = {request['handIndex']: tuple(request['startingStacks'])}
        raw, _ = effective_observation(request)
        action = runtime.decide(raw)
        return self.normalize(action, request), runtime.last_trace.get('fallback_reason')

    def close(self):
        for runtime in self.instances.values():
            runtime._policy_executor.shutdown(wait=False, cancel_futures=True)
