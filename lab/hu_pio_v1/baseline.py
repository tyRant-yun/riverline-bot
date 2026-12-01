"""B01 verification only: qualify neither the Pio codec nor Bot strength."""
from collections import Counter
import importlib.util
import json
from pathlib import Path
import random
import subprocess
import sys
from time import perf_counter

from .harness import (DECK, PROVIDER, ProductBot, ProtocolError, Rules, fingerprint,
                      observation, play_hand, validate_action)

SOURCE = Path(__file__).resolve().parents[2]


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def git(root, *args):
    return subprocess.check_output(['git', *args], cwd=root, text=True).strip()


def verify_identity(spec):
    product = Path(spec['productRoot']).resolve()
    if git(product, 'rev-parse', 'HEAD') != spec['productCommit']:
        raise ValueError('product_commit_changed')
    expected_drivers = spec['productArtifactHashes']
    required_drivers = {'engines/rules/helper.py', 'engines/bot/worker.py',
                        'runtime/bots/registry.ts', 'contracts/bot.ts',
                        'runtime/store.ts', 'package-lock.json'}
    if set(expected_drivers) != required_drivers:
        raise ValueError('product_driver_file_set_changed')
    for name, digest in expected_drivers.items():
        if fingerprint(product / name) != digest:
            raise ValueError('product_driver_changed: ' + name)
    source = read(product / 'engines/bot/source.json')
    if source != read(SOURCE / 'adapters/riverline/source.json'):
        raise ValueError('source_manifest_changed')
    package = product / '.data/bots/hu-v2.2.2-m1'
    if read(package / 'manifest.json') != source:
        raise ValueError('installed_manifest_changed')
    for name, digest in spec['coreHashes'].items():
        if (source['files'].get(name) != digest
                or fingerprint(package / name) != digest
                or fingerprint(SOURCE / 'submission' / name) != digest):
            raise ValueError('frozen_core_changed: ' + name)
    if set(source['files']) != set(spec['coreHashes']):
        raise ValueError('core_file_set_changed')
    for relative, digest in spec['inputHashes'].items():
        if fingerprint(product / relative) != digest:
            raise ValueError('input_changed: ' + relative)
    lock = read(product / 'components.lock.json')
    for entry in lock['components']['bot']['files']:
        if fingerprint(product / entry['productPath']) != entry['sha256']:
            raise ValueError('pinned_adapter_changed')
    review_path = product / 'engines/bot/review_ranges.py'
    loader = importlib.util.spec_from_file_location('_b01_review_adapter', review_path)
    review = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(review)
    # The live package may contain historical __pycache__ files. Leave it untouched;
    # offline review deliberately requires the existing clean research copy.
    diagnostic_package = product / spec['dataRoot'] / 'verified-bot'
    review.verify_package(diagnostic_package, PROVIDER)
    for name, digest in spec['coreHashes'].items():
        if fingerprint(diagnostic_package / name) != digest:
            raise ValueError('diagnostic_core_changed')
    return product, diagnostic_package, source, review, {
        'productCommit': spec['productCommit'], 'sourceCommit': git(SOURCE, 'rev-parse', 'HEAD'),
        'sourceDiff': git(SOURCE, 'status', '--short'), 'provider': PROVIDER,
        'coreHashes': spec['coreHashes'], 'python': sys.version.split()[0],
        'productArtifacts': expected_drivers,
        'productDriverDiff': git(product, 'diff', '--name-only', 'HEAD', '--',
                                 *sorted(required_drivers)),
        'harnessFiles': {p.name: fingerprint(p) for p in sorted(Path(__file__).parent.iterdir())
                         if p.suffix in ('.py', '.mjs')},
        'botEntry': 'BotRegistry -> HuWorker -> engines/bot/worker.py -> V2Runtime',
        'rulesEntry': 'engines/rules/helper.py -> PokerKit0.7.8',
        'legacyEngineUsed': False,
        'livePackage': str(package), 'offlineDiagnosticPackage': str(diagnostic_package),
        'sameCoreBytesVerified': True,
    }


def deck_for(cards, actor):
    remaining = [c for c in DECK if c not in cards]
    holes = [remaining[:2], remaining[:2]]
    holes[actor] = list(cards)
    holes[1 - actor] = remaining[:2]
    return holes[0] + holes[1] + remaining[2:]


def check_contexts(product, spec, rules, review, package, source):
    base = product / spec['dataRoot']
    nodes = read(base / 'audit-bot-comparison-v1/node-comparison.json')
    export = read(base / 'export-research-v1/export-receipt.json')
    originals = {}
    for entry in export['sourceFiles']:
        path = base / 'export-research-v1' / entry['json']
        if fingerprint(path) != entry['jsonSha256']:
            raise ValueError('export_json_changed')
        originals[entry['file']] = read(path)
    rows, action_count = [], 0
    with review.policy_modules(package, source) as modules:
        contracts, policy = modules
        for index, node in enumerate(nodes):
            old = node['publicRequest']
            view = rules.replay(deck_for(['As', 'Ah'], old['actor']), old['history'])
            request = observation(view, hand_key=f'forced-{index}')
            for key in ('actor', 'stacks', 'bets', 'pot', 'legal', 'street', 'history'):
                if request[key] != old[key]:
                    raise ProtocolError('reference_rule_mismatch: ' + key)
            original = next(n for n in originals[node['file']]['decisions']
                            if n['pathInferred'] == node['path'])
            menu = []
            for entry in original['actionsInferredInStorageOrder']:
                action = {'kind': entry['kind']}
                if action['kind'] == 'raise':
                    action['amount'] = entry['raiseToSourceChips'] * 10
                validate_action(action, view['legal'])
                menu.append(action)
                action_count += 1
            snap = contracts.capture(review.hu_raw(request), 100, request['startingStacks'])
            decision, _ = policy.choose(snap)  # isolated offline diagnostic, never Bot input
            rows.append({'file': node['file'], 'path': node['path'], 'actor': snap.hero_seat,
                         'context': snap.preflop_context, 'priceKey': snap.preflop_price_key,
                         'offGrid': snap.preflop_off_grid, 'ledger': snap.ledger.status,
                         'aaReasonOffline': decision.reason, 'referenceMenu': menu,
                         'prior50388EvidenceReused': True,
                         'priorBotActionCounts': node['botUniformComboActionCounts']})
    if len(rows) != 38 or action_count != 103:
        raise ProtocolError('reference_counts_changed')
    return rows, action_count


def check_worker_cases(product, spec, rules, bot):
    base = product / spec['dataRoot'] / 'audit-bot-comparison-v1'
    nodes = read(base / 'node-comparison.json')
    rows = []
    for index, case in enumerate(read(base / 'worker-parity.json')['results']):
        node = next(n for n in nodes if n['file'] == case['file'] and n['path'] == case['path'])
        view = rules.replay(deck_for(case['ownCards'], node['actor']),
                            node['publicRequest']['history'])
        request = observation(view, hand_key=f'parity-{index}', session_key=f'parity-{index}')
        reply = bot.decide(request)
        if (reply['executed'] != PROVIDER or reply.get('fallback')
                or reply['action'] != case['workerAction']):
            raise ProtocolError('worker_parity_failed')
        rows.append({'file': case['file'], 'path': case['path'], 'ownCards': case['ownCards'],
                     'reply': reply})
    if len(rows) != 8:
        raise ProtocolError('worker_case_count_changed')
    return rows


def check_hidden_state(rules, bot):
    first = list(DECK)
    rest = [c for c in reversed(first) if c not in first[2:4]]
    altered = rest[:2] + first[2:4] + rest[2:]
    one, two = rules.replay(first), rules.replay(altered)
    # Add diagnostics to the parent view, not to the strict Bot request.
    two['answer'] = {'synthetic': 'must never cross boundary'}
    a, b = observation(one), observation(two)
    if a != b:
        raise ProtocolError('hidden_state_leaked_to_observation')
    ra, rb = bot.decide(a), bot.decide(b)
    if ra['action'] != rb['action'] or ra.get('fallback') or rb.get('fallback'):
        raise ProtocolError('hidden_state_changed_action')
    return {'identicalVisibleRequest': True, 'identicalAction': ra['action'],
            'opponentAndFutureChanged': True, 'syntheticAnswerExcluded': True}


def execute(command, spec_path, output):
    spec = read(spec_path)
    product = Path(spec['productRoot']).resolve()
    root = (product / spec['outputRoot']).resolve()
    output = Path(output).resolve()
    if output == root or not output.is_relative_to(root):
        raise ValueError('Output must be a new child of the declared isolated output root')
    output.mkdir(parents=True, exist_ok=False)
    started = perf_counter()
    result = {'status': 'running', 'command': command, 'specSha256': fingerprint(spec_path),
              'strategyChanged': False, 'dataAdmitted': False, 'overallStrengthVerified': False,
              'scope': 'B01 baseline engineering; no strength inference'}
    rules = bot = None
    try:
        product, package, source, review, identity = verify_identity(spec)
        result['identity'] = identity
        rules = Rules(product)
        contexts, action_count = check_contexts(product, spec, rules, review, package, source)
        (output / 'coverage.json').write_text(json.dumps(contexts, indent=2) + '\n', encoding='utf-8')
        result['replayedContexts'] = len(contexts)
        result['referenceLegalActions'] = action_count
        result['priorEnumeration'] = {'decisions': 50388, 'status': 'reused-hash-pinned-evidence',
                                      'newlyEnumerated': False}
        if command == 'baseline':
            bot = ProductBot(product)
            result['workerCases'] = check_worker_cases(product, spec, rules, bot)
            result['hiddenStateCheck'] = check_hidden_state(rules, bot)
            hands = []
            for seed in spec['smokeSeeds']:
                rng = random.Random(seed)
                for number in range(spec['decksPerSeed']):
                    deck = rng.sample(list(DECK), 52)
                    for dealer in (0, 1):
                        key = f'b01-smoke-{seed}-{number}-{dealer}'
                        hand = play_hand(rules, bot, deck, dealer=dealer, hand_key=key,
                                         hand_index=len(hands) + 1)
                        hands.append({'seed': seed, 'deckIndex': number, **hand})
            (output / 'synthetic-smoke-hands.json').write_text(
                json.dumps(hands, indent=2) + '\n', encoding='utf-8')
            decisions = [d for h in hands for d in h['decisions']]
            result['syntheticSmoke'] = {
                'hands': len(hands), 'seeds': spec['smokeSeeds'], 'dealers': [0, 1],
                'decisions': len(decisions),
                'streetDecisionCounts': dict(Counter(d['street'] for d in decisions)),
                'providerCounts': dict(Counter(d['reply']['executed'] for d in decisions)),
                'fallbacks': sum(bool(d['reply'].get('fallback')) for d in decisions),
                'purpose': 'synthetic rules/transport smoke; not strength or payoff estimation'}
            if result['syntheticSmoke']['fallbacks']:
                raise ProtocolError('unexpected_smoke_fallback')
        result['status'] = 'passed'
    except Exception as error:
        result.update(status='failed', error=f'{type(error).__name__}: {error}')
    finally:
        if bot:
            bot.close()
        if rules:
            rules.close()
        result['elapsedSeconds'] = round(perf_counter() - started, 3)
        (output / 'receipt.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n',
                                             encoding='utf-8')
    return result
