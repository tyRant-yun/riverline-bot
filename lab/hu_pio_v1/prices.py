"""B02a synthetic price diagnostics; no strategy mutation or reference-frequency use."""
from collections import Counter
from itertools import combinations
import json
from pathlib import Path
import sys
from time import perf_counter

from .baseline import deck_for, read, verify_identity
from .harness import (DECK, PROVIDER, ProductBot, ProtocolError, Rules, fingerprint,
                      observation, validate_action)

COMBOS = tuple(combinations(DECK, 2))
PROBES = (('As', 'Ah'), ('As', '5s'), ('As', '2s'), ('7s', '6s'),
          ('Qd', '2c'), ('Tc', '4d'))
ROUTES = frozenset(('_simple_btn_first_in', '_simple_bb_vs_open',
                    '_simple_btn_vs_3bet', '_safe_btn_vs_3bet_boundary',
                    '_simple_bb_vs_4bet', '_simple_vs_limp_raise', '_legacy_preflop'))


def action_key(action):
    return f'raise:{action["amount"]}' if action['kind'] == 'raise' else action['kind']


def prefix_key(history):
    # Call price is implied by the rule ledger. Only a raise has an independent size.
    return tuple((e['actor'], e['kind'], e.get('amount') if e['kind'] == 'raise' else None,
                  e['street']) for e in history)


def scenarios(spec):
    if spec.get('schema') != 'riverline-hu-prices/1':
        raise ValueError('price_schema_required')
    required = {'openTo': {199, 200, 201, 224, 225, 226, 249, 250, 251,
                           259, 260, 261, 299, 300, 301},
                'threeBetTo': {599, 600, 601, 699, 700, 701, 749, 750, 751,
                               799, 800, 801, 899, 900, 901, 999, 1000, 1001,
                               1049, 1050, 1051, 1099, 1100, 1101},
                'fourBetTo': {1648, 1649, 1650, 1651, 1652},
                'limpIsoTo': {250, 300, 400, 500, 600}}
    for field, values in required.items():
        actual = spec.get(field)
        if (not isinstance(actual, list) or any(type(v) is not int for v in actual)
                or len(actual) != len(values) or set(actual) != values):
            raise ValueError('frozen_price_matrix_changed: ' + field)
    result = [{'id': 'first-in', 'actions': [], 'context': 'FIRST_IN'},
              {'id': 'limp-option', 'actions': [{'actor': 1, 'kind': 'call', 'amount': 50}],
               'context': 'BB_LIMP_OPTION'}]
    for value in spec['openTo']:
        result.append({'id': f'open-{value}',
                       'actions': [{'actor': 1, 'kind': 'raise', 'amount': value}],
                       'context': 'VS_OPEN', 'expectRuleRejection': value < 200})
    for value in spec['threeBetTo']:
        result.append({'id': f'3bet-{value}', 'context': 'VS_3BET', 'actions': [
            {'actor': 1, 'kind': 'raise', 'amount': 250},
            {'actor': 0, 'kind': 'raise', 'amount': value}]})
    for value in spec['fourBetTo']:
        result.append({'id': f'4bet-{value}', 'context': 'VS_4BET', 'actions': [
            {'actor': 1, 'kind': 'raise', 'amount': 250},
            {'actor': 0, 'kind': 'raise', 'amount': 750},
            {'actor': 1, 'kind': 'raise', 'amount': value}]})
    for value in spec['limpIsoTo']:
        result.append({'id': f'limp-iso-{value}', 'context': 'VS_LIMP_RAISE', 'actions': [
            {'actor': 1, 'kind': 'call', 'amount': 50},
            {'actor': 0, 'kind': 'raise', 'amount': value}]})
    return result


def observed_route(policy, snapshot):
    """Trace the actual frozen dispatcher once, rather than infer routes from offGrid."""
    calls = []
    prior = sys.getprofile()

    def profile(frame, event, _argument):
        name = frame.f_code.co_name
        if (event == 'call' and frame.f_globals is policy.__dict__
                and name in ROUTES):
            calls.append(name)

    try:
        sys.setprofile(profile)
        policy.choose(snapshot)
    finally:
        sys.setprofile(prior)
    if not calls:
        raise ProtocolError('unrecognized_frozen_route')
    return calls


def decide_offline(modules, review, request):
    contracts, policy = modules
    snapshot = contracts.capture(review.hu_raw(request), 100, request['startingStacks'])
    decision, _ = policy.choose(snapshot)
    action, fallback = policy.legalize(snapshot, decision)
    raw = action.to_dict()
    kind = raw['action']
    if kind == 'all_in':
        kind = 'raise'
        raw['amount'] = next(a['max'] for a in request['legal'] if a['kind'] == 'raise')
    value = {'kind': kind, **({'amount': raw['amount']} if kind == 'raise' else {})}
    validate_action(value, request['legal'])
    if snapshot.ledger.status != 'consistent':
        raise ProtocolError('synthetic_price_ledger_conflict')
    return snapshot, decision, value, fallback


def enumerate_request(request, modules, review, *, combos=COMBOS):
    counts, reasons = Counter(), Counter()
    snapshot = None
    fallback_count = 0
    for cards in combos:
        current = {**request, 'ownCards': list(cards)}
        snapshot, decision, action, fallback = decide_offline(modules, review, current)
        counts[action_key(action)] += 1
        reasons[decision.reason] += 1
        fallback_count += bool(fallback)
    if snapshot is None:
        raise ValueError('empty_combo_set')
    if fallback_count:
        raise ProtocolError('unexpected_offline_legalization_fallback')
    return {'comboCount': sum(counts.values()), 'actions': dict(counts),
            'reasons': dict(reasons), 'offGrid': snapshot.preflop_off_grid,
            'context': snapshot.preflop_context, 'priceKey': snapshot.preflop_price_key,
            'ledger': snapshot.ledger.status,
            'routeCalls': observed_route(modules[1], snapshot),
            'legalizationFallbackCount': fallback_count}


def reference_menus(product, baseline):
    base = product / baseline['dataRoot']
    receipt = read(base / 'export-research-v1/export-receipt.json')
    nodes = read(base / 'audit-bot-comparison-v1/node-comparison.json')
    menus = {}
    for entry in receipt['sourceFiles']:
        path = base / 'export-research-v1' / entry['json']
        if fingerprint(path) != entry['jsonSha256']:
            raise ValueError('reference_menu_input_changed')
        document = read(path)
        for node in document['decisions']:
            audit = next(n for n in nodes if n['file'] == entry['file']
                         and n['path'] == node['pathInferred'])
            key = prefix_key(audit['publicRequest']['history'])
            actions = []
            for action in node['actionsInferredInStorageOrder']:
                actions.append({'kind': action['kind'], **(
                    {'amount': action['raiseToSourceChips'] * 10}
                    if action['kind'] == 'raise' else {})})
            menus.setdefault(key, []).append({'file': entry['file'], 'path': node['pathInferred'],
                                             'actor': audit['actor'], 'actions': actions})
    return menus


def compare_menus(counts, menus):
    """Uniform legal-combo coverage counts only; no conditional frequency comparison."""
    result = []
    total = sum(counts.values())
    for menu in menus:
        exact = {action_key(a) for a in menu['actions']}
        kinds = {a['kind'] for a in menu['actions']}
        matched = sum(n for key, n in counts.items() if key in exact)
        kind_only = sum(n for key, n in counts.items()
                        if key not in exact and key.split(':')[0] in kinds)
        result.append({'file': menu['file'], 'path': menu['path'], 'actions': menu['actions'],
                       'provisionalExactMenuMatchCombos': matched,
                       'sameKindDifferentSizeCombos': kind_only,
                       'missingActionKindCombos': total - matched - kind_only,
                       'menuSemanticsQualified': False, 'actionEV': None})
    return result


def audit_case(case, dealer, rules, modules, review, bot, menus, *, combos=COMBOS,
               probes=PROBES):
    swap = 1 - dealer
    actions = [{**a, 'actor': a['actor'] ^ swap} for a in case['actions']]
    view = rules.replay(list(DECK), actions, dealer=dealer)
    request = observation(view, dealer=dealer, hand_key=f'price-{case["id"]}-{dealer}',
                          session_key=f'price-{case["id"]}-{dealer}')
    row = enumerate_request(request, modules, review, combos=combos)
    if row['context'] != case['context']:
        raise ProtocolError('synthetic_context_changed')
    # Map only public actors back to the reference helper's local seats.
    local_history = [{**a, 'actor': a['actor'] ^ swap} for a in request['history']]
    candidate_menus = menus.get(prefix_key(local_history), [])
    if any(menu['actor'] != (view['actor'] ^ swap) for menu in candidate_menus):
        raise ProtocolError('reference_actor_mismatch')
    row.update(caseId=case['id'], dealer=dealer, actor=view['actor'],
               legal=view['legal'], publicHistory=request['history'],
               historyReachAssessed=False,
               referenceMenus=compare_menus(row['actions'], candidate_menus), workerChecks=[])
    for cards in probes:
        current = {**request, 'ownCards': list(cards)}
        _, _, expected, _ = decide_offline(modules, review, current)
        reply = bot.decide(current)
        if (reply['executed'] != PROVIDER or reply.get('fallback')
                or reply['action'] != expected):
            raise ProtocolError('price_worker_parity_failed')
        row['workerChecks'].append({'ownCards': list(cards), 'action': reply['action'],
                                    'executed': reply['executed'], 'fallback': reply.get('fallback')})
    return row


def reject_invalid(case, dealer, product):
    rules = Rules(product)
    try:
        rules.replay(list(DECK), dealer=dealer)  # ensure the authority is healthy first
        actions = [{**a, 'actor': a['actor'] ^ (1 - dealer)} for a in case['actions']]
        try:
            rules.replay(list(DECK), actions, dealer=dealer)
        except ProtocolError as error:
            if not str(error).startswith('remote_error:'):
                raise
            expected = 'remote_error: The amount 199 is below the minimum allowed 200.'
            if str(error) != expected:
                raise ProtocolError('unexpected_rule_rejection: ' + str(error)) from error
            return {'caseId': case['id'], 'dealer': dealer,
                    'status': 'rule-rejected-as-expected', 'error': str(error)}
        raise ProtocolError('invalid_price_was_accepted')
    finally:
        rules.close()


def execute_prices(spec_path, output):
    spec = read(spec_path)
    cases = scenarios(spec)
    baseline_path = Path(spec_path).resolve().parent / spec['baselineSpec']
    if fingerprint(baseline_path) != spec['baselineSpecSha256']:
        raise ValueError('baseline_spec_changed')
    baseline = read(baseline_path)
    product = Path(baseline['productRoot']).resolve()
    output = Path(output).resolve()
    root = (product / baseline['outputRoot']).resolve()
    if output == root or not output.is_relative_to(root):
        raise ValueError('Output must be a new child of the declared isolated output root')
    output.mkdir(parents=True, exist_ok=False)
    started = perf_counter()
    receipt = {'status': 'running', 'command': 'prices', 'stage': 'B02a',
               'specSha256': fingerprint(spec_path), 'baselineSpecSha256': fingerprint(baseline_path),
               'strategyChanged': False, 'dataAdmitted': False, 'overallStrengthVerified': False,
               'scope': 'synthetic fixed-public-history coverage, not conditional frequencies',
               'dataGate': {'D1': 'not-available', 'D2': 'not-available', 'D3': 'not-available'}}
    rules = bot = None
    try:
        product, package, source, review, identity = verify_identity(baseline)
        receipt['identity'] = identity
        menus = reference_menus(product, baseline)
        rules, bot = Rules(product), ProductBot(product)
        rows, invalid = [], []
        with review.policy_modules(package, source) as modules:
            for case in cases:
                for dealer in (0, 1):
                    if case.get('expectRuleRejection'):
                        invalid.append(reject_invalid(case, dealer, product))
                    else:
                        rows.append(audit_case(case, dealer, rules, modules, review, bot, menus))
        for case in cases:
            if case.get('expectRuleRejection'):
                continue
            a, b = [row for row in rows if row['caseId'] == case['id']]
            for key in ('actions', 'reasons', 'offGrid', 'context', 'routeCalls', 'referenceMenus'):
                if a[key] != b[key]:
                    raise ProtocolError('physical_rotation_mismatch: ' + key)
        (output / 'price-matrix.json').write_text(json.dumps(rows, indent=2) + '\n', encoding='utf-8')
        receipt.update(status='passed', validPhysicalContexts=len(rows), invalidCases=invalid,
                       uniquePublicContexts=len(rows) // 2,
                       uniqueComboContexts=sum(r['comboCount'] for r in rows if r['dealer'] == 1),
                       newlyEnumeratedDecisions=sum(r['comboCount'] for r in rows),
                       workerChecks=sum(len(r['workerChecks']) for r in rows),
                       legalizationFallbackCount=0, workerFallbackCount=0,
                       physicalRotationParity='passed',
                       weighting='uniform 1326-combo coverage counts; not reach-weighted strategy frequencies')
        experiment = {'stage': 'B02b', 'status': 'blocked-by-D1-for-reference-driven-strategy',
                      'canRunStrategyExperiment': False, 'baseline': identity,
                      'scope': 'one open/3bet or limp-iso size at a time, then freeze',
                      'requiredBeforeRun': ['qualified model/node/menu identity',
                                            'freeze exact single-factor treatment and fallback',
                                            'same private cards, public prefixes and budgets',
                                            'legality, observation and downstream coverage gates',
                                            'independent strength evaluation before strength claims'],
                      'notChosen': 'No candidate raise-to size or frequency has been installed'}
        (output / 'next-experiment-gates.json').write_text(
            json.dumps(experiment, indent=2) + '\n', encoding='utf-8')
    except Exception as error:
        receipt.update(status='failed', error=f'{type(error).__name__}: {error}')
    finally:
        if bot:
            bot.close()
        if rules:
            rules.close()
        receipt['elapsedSeconds'] = round(perf_counter() - started, 3)
        (output / 'receipt.json').write_text(json.dumps(receipt, indent=2) + '\n', encoding='utf-8')
    return receipt
