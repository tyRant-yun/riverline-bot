"""Explicit synthetic tests only. Production acceptance uses Solver's real handoff."""
from itertools import combinations
import json
from pathlib import Path
import sys
from uuid import UUID

import pytest

from hu_cfr_reference import PROVIDER
from hu_cfr_reference.blueprint import DECK, SCHEMA_SHA, canonical, hand_class, sha, tree_hash
from hu_cfr_reference.client import Client
from hu_cfr_reference.contracts import validate_reply
from hu_cfr_reference.package import load_package
from lab.hu_reference.prepare import SCHEMA, build_package


def fixture_document():
    classes = sorted({hand_class(c) for c in combinations(DECK, 2)})
    rows = [[.2, .3, .5] for _ in classes]
    document = {
        'contract': 'riverline-hu-blueprint/1', 'id': 'explicit-synthetic-unit-fixture',
        'source': {'kind': 'synthetic-test', 'label': 'explicit unit test, not training data',
                   'sha256': '1' * 64, 'formatProfile': 'fe7954d5-hu-micro/1',
                   'decoderRevision': 'synthetic-test/1',
                   'encodingHypothesis': 'u16-le-action-major-div65535-last-residual'},
        'rules': {'originPlayers': 2, 'effectiveStack': 10000, 'smallBlind': 50, 'bigBlind': 100,
                  'ante': 0, 'rake': 'zero-assumed', 'amountUnit': 'centibb',
                  'raiseSemantics': 'raise-to-current-street'},
        'classOrder': classes, 'comboOrder': [''.join(c) for c in combinations(DECK, 2)],
        'rootRanges': [[1.0] * 1326, [1.0] * 1326],
        'nodes': [{'sourceOffset': 0, 'path': [], 'actor': 'SB',
                   'actions': [{'kind': 'fold'}, {'kind': 'call'}, {'kind': 'raise', 'raiseTo': 250}],
                   'policy': {'status': 'candidate', 'rows': rows}},
                  {'sourceOffset': 100, 'path': [{'actor': 'SB', 'kind': 'raise', 'raiseTo': 250}],
                   'actor': 'BB', 'actions': [{'kind': 'fold'}, {'kind': 'call'}, {'kind': 'raise', 'raiseTo': 750}],
                   'policy': {'status': 'candidate', 'rows': rows}}]}
    document['treeHash'] = tree_hash(document)
    return document


def request(dealer=1):
    bets = [100, 50] if dealer == 1 else [50, 100]
    return {'contract': 'riverline-bot/2', 'requestId': str(UUID(int=1)), 'handId': str(UUID(int=2)),
            'sessionId': str(UUID(int=3)), 'revision': 0, 'sequence': 0, 'playerId': 'synthetic-unit',
            'originPlayers': 2, 'actor': dealer, 'dealerSeat': dealer, 'street': 0,
            'ownCards': ['As', 'Ah'], 'board': [], 'stacks': [10000 - b for b in bets],
            'startingStacks': [10000, 10000], 'bets': bets, 'active': [True, True], 'pot': 150,
            'smallBlind': 50, 'bigBlind': 100, 'handIndex': 1, 'history': [],
            'legal': [{'kind': 'fold'}, {'kind': 'call', 'amount': 50}, {'kind': 'raise', 'min': 200, 'max': 10000}],
            'seed': 'explicit-synthetic-unit-0', 'budgetMs': 100}


def prepare_fixture(tmp_path, document=None):
    document = fixture_document() if document is None else document
    data = canonical(document) + b'\n'
    path = tmp_path / 'fixture.json'
    path.write_bytes(data)
    return build_package(path, sha(data), document['treeHash'], tmp_path / 'package', synthetic=True)


@pytest.fixture
def runtime(tmp_path):
    bundle = prepare_fixture(tmp_path)
    value, _, _ = load_package(bundle['path'], bundle['manifestSha256'], allow_synthetic=True)
    try:
        yield value
    finally:
        value.core.close()


def test_shared_schema_and_synthetic_production_rejection(tmp_path):
    assert sha(SCHEMA.read_bytes()) == SCHEMA_SHA
    bundle = prepare_fixture(tmp_path)
    with pytest.raises(ValueError, match='synthetic'):
        load_package(bundle['path'], bundle['manifestSha256'])
    with pytest.raises(ValueError, match='manifest_hash'):
        load_package(bundle['path'], '0' * 64, allow_synthetic=True)


@pytest.mark.parametrize('change', ['sum', 'reverse-combo', 'class', 'tree', 'actor', 'path'])
def test_corrupt_semantics_refused_before_strategy_loading(tmp_path, change):
    doc = fixture_document()
    if change == 'sum':
        doc['nodes'][0]['policy']['rows'][0] = [.1, .1, .1]
    elif change == 'reverse-combo':
        doc['comboOrder'][1] = doc['comboOrder'][0][2:] + doc['comboOrder'][0][:2]
    elif change == 'class':
        doc['classOrder'][0] = 'AAs'
    elif change == 'actor':
        doc['nodes'][1]['actor'] = 'SB'
        doc['treeHash'] = tree_hash(doc)
    elif change == 'path':
        doc['nodes'][1]['path'][0]['raiseTo'] = 251
        doc['treeHash'] = tree_hash(doc)
    else:
        doc['treeHash'] = '0' * 64
    with pytest.raises(ValueError):
        prepare_fixture(tmp_path, doc)


def test_mixing_seed_changes_retry_and_button_rotation_are_reproducible(runtime):
    a, b = request(1), request(0)
    assert runtime.decide(a)['action'] == runtime.decide(b)['action']
    first = runtime.decide(a)
    assert first['source'] == PROVIDER and first['fallback'] is None
    a['requestId'] = str(UUID(int=1000))
    assert runtime.decide(a)['action'] == first['action']
    outcomes = set()
    for seed in range(200):
        a['seed'] = f'explicit-synthetic-unit-{seed}'
        outcomes.add(runtime.decide(a)['action']['kind'])
    assert outcomes == {'call', 'fold', 'raise'}


@pytest.mark.parametrize('depth', [50, 30, 20])
def test_other_depth_falls_back_to_unchanged_core_with_explicit_origin(runtime, depth):
    r = request()
    r['startingStacks'] = [depth * 100] * 2
    r['stacks'] = [depth * 100 - b for b in r['bets']]
    reply = runtime.decide(r)
    assert reply['fallback'] == 'unsupported-depth' and reply['policy']['origin'] == 'frozen-core'


@pytest.mark.parametrize('patch', [{'answer': {}}, {'opponentCards': ['Ks', 'Kh']}, {'deck': []},
                                  {'originPlayers': 6}, {'pot': 151}, {'sequence': 1}])
def test_leaks_forged_ledger_or_sixmax_do_not_enter_policy(runtime, patch):
    with pytest.raises(ValueError):
        runtime.decide({**request(), **patch})


def test_exact_tree_not_nearest_size_and_bad_live_amounts_are_distinct(runtime):
    r = request()
    r.update(actor=0, sequence=1, bets=[100, 251], stacks=[9900, 9749], pot=351,
             history=[{'actor': 1, 'kind': 'raise', 'amount': 251, 'street': 0}],
             legal=[{'kind': 'fold'}, {'kind': 'call', 'amount': 151}, {'kind': 'raise', 'min': 402, 'max': 10000}])
    assert runtime.decide(r)['fallback'] == 'off-tree'
    r['history'][0]['amount'] = 250
    with pytest.raises(ValueError, match='ledger_conflict'):
        runtime.decide(r)


def test_known_zero_and_unavailable_are_explicit_frozen_fallbacks(tmp_path):
    doc = fixture_document()
    doc['rootRanges'][1] = [0.0] * 1326
    bundle = prepare_fixture(tmp_path, doc)
    runtime, _, _ = load_package(bundle['path'], bundle['manifestSha256'], allow_synthetic=True)
    try:
        assert runtime.decide(request())['fallback'] == 'zero-reach'
        assert runtime.blueprint.public_prefix([])['reachStatus'] == 'zero-reach'
    finally:
        runtime.core.close()


def test_unavailable_policy_low_budget_and_postflop_switch_are_distinct(tmp_path):
    doc = fixture_document()
    doc['nodes'][0]['policy'] = {'status': 'unavailable', 'reason': 'invalid-frequency'}
    bundle = prepare_fixture(tmp_path, doc)
    runtime, _, _ = load_package(bundle['path'], bundle['manifestSha256'], allow_synthetic=True)
    try:
        assert runtime.decide(request())['fallback'] == 'unavailable:invalid-frequency'
        assert runtime.blueprint.public_prefix([])['reason'] == 'invalid-frequency'
        low = request()
        low['budgetMs'] = 1
        reply = runtime.decide(low)
        assert reply['fallback'] == 'low-budget' and reply['policy']['origin'] == 'legal-safe'
        post = request()
        post.update(actor=0, street=1, sequence=2, board=['2c', '7d', 'Ts'], pot=500,
                    stacks=[9750, 9750], bets=[0, 0],
                    history=[{'actor': 1, 'kind': 'raise', 'amount': 250, 'street': 0},
                             {'actor': 0, 'kind': 'call', 'street': 0}],
                    legal=[{'kind': 'check'}, {'kind': 'raise', 'min': 100, 'max': 9750}])
        result = runtime.decide(post)
        assert result['fallback'] == 'postflop-frozen-core'
        assert result['switchPoint'] == {'sequence': 2, 'street': 1, 'reason': 'postflop-frozen-core'}
    finally:
        runtime.core.close()


def test_public_source_and_actual_bot_range_interfaces_do_not_take_real_holes(runtime):
    source = runtime.blueprint.public_prefix([])
    assert source['actualCompleteBotRange'] is False
    public = request()
    del public['ownCards']
    result = runtime.bot_ranges([{'request': public, 'action': {'kind': 'raise', 'amount': 250}}], [])
    assert all(w == .5 for w in result['factorsBB_SB'][1])
    assert all(w == 1 for w in result['factorsBB_SB'][0])
    assert result['conditionedOnRealPrivateCards'] is False
    with pytest.raises(ValueError, match='real_private'):
        runtime.bot_ranges([{'request': request(), 'action': {'kind': 'fold'}}], [])
    with pytest.raises(ValueError, match='invalid_public_path'):
        runtime.blueprint.public_prefix([{'actor': 'bad', 'kind': 'raise', 'raiseTo': 250}])
    unavailable = runtime.bot_ranges([{'request': public, 'action': {'kind': 'fold'},
                                      'execution': {'origin': 'legal-safe', 'coreFallback': 'local_deadline',
                                                    'fallback': 'parent-deadline'}}], [])
    assert unavailable['status'] == 'unavailable'


def test_real_independent_worker_restarts_with_identical_action(tmp_path):
    bundle = prepare_fixture(tmp_path)
    values = []
    for _ in range(2):
        client = Client(bundle['path'], bundle['manifestSha256'], synthetic=True)
        try:
            assert client.ready['testOnly'] is True
            values.append(client.decide(request())['action'])
        finally:
            client.close()
    assert values[0] == values[1]
    path = Path(bundle['path']) / 'blueprint.json'
    path.write_bytes(path.read_bytes()[:-3])
    with pytest.raises(Exception):
        Client(bundle['path'], bundle['manifestSha256'], synthetic=True)


def test_resealed_package_cannot_change_the_frozen_release(tmp_path):
    bundle = prepare_fixture(tmp_path)
    root = Path(bundle['path'])
    target = root / 'core/poker.py'
    target.write_bytes(target.read_bytes() + b'\n')
    manifest = json.loads((root / 'manifest.json').read_text())
    manifest['files']['core/poker.py'] = sha(target.read_bytes())
    data = canonical(manifest) + b'\n'
    (root / 'manifest.json').write_bytes(data)
    with pytest.raises(ValueError, match='frozen_core_hash'):
        load_package(root, sha(data), allow_synthetic=True)


def test_reply_rejects_boolean_identity_extra_answer_and_cross_tree_metadata(runtime):
    original = runtime.decide(request())
    ready = {'scenarioId': runtime.blueprint.id, 'blueprintSha256': runtime.blueprint.file_sha,
             'treeHash': runtime.blueprint.tree_hash, 'sourceSha256': runtime.blueprint.source['sha256']}
    for patch in ({'revision': False}, {'answer': {}}, {'source': 'hu-v2.2.2-experimental'}):
        with pytest.raises(ValueError):
            validate_reply({**original, **patch}, request(), ready)
    bad = {**original, 'policy': {**original['policy'], 'treeHash': '0' * 64}}
    with pytest.raises(ValueError, match='source-mismatch'):
        validate_reply(bad, request(), ready)


@pytest.mark.parametrize('mode', ['late', 'crash', 'illegal', 'stale'])
def test_independent_parent_quarantines_faults_and_publishes_legal_safe(tmp_path, mode):
    bundle = prepare_fixture(tmp_path)
    greeting = {'ready': True, 'source': PROVIDER, 'contract': 'riverline-bot/2', 'testOnly': True,
                'scenarioId': bundle['blueprintId'], 'treeHash': bundle['treeHash'],
                'blueprintSha256': bundle['blueprintSha256'], 'sourceSha256': bundle['sourceSha256']}
    policy = {'origin': 'cfr-preflop', 'blueprintId': bundle['blueprintId'],
              'blueprintSha256': bundle['blueprintSha256'], 'treeHash': bundle['treeHash'],
              'sourceSha256': bundle['sourceSha256'], 'nodeOffset': 0, 'coreFallback': None}
    body = ("time.sleep(.2)" if mode == 'late' else "sys.exit(2)" if mode == 'crash' else
            "r['sequence']+=1" if mode == 'stale' else "a={'kind':'raise','amount':99999}")
    script = ("import sys,json,time\nprint(" + repr(json.dumps(greeting)) + ",flush=True)\n"
              "r=json.loads(sys.stdin.readline());a={'kind':'fold'}\n" + body + "\n"
              "reply={k:r[k] for k in ('requestId','handId','revision','sequence')}\n"
              "reply.update(source='hu-cfr-reference/0.1',action=a,elapsedMs=1,fallback=None,switchPoint=None,policy="
              + repr(policy) + ")\nprint(json.dumps({'ok':True,'reply':reply}),flush=True)\n")
    client = Client(bundle['path'], bundle['manifestSha256'], synthetic=True,
                    command=[sys.executable, '-B', '-u', '-c', script])
    try:
        r = request()
        r['budgetMs'] = 50
        reply = client.decide(r)
        assert reply['policy']['origin'] == 'legal-safe' and reply['fallback']
        assert reply['action'] == {'kind': 'fold'} and client.child is None
        if mode == 'illegal':
            assert reply['fallback'] == 'illegal_raise_to'
        if mode == 'stale':
            assert reply['fallback'] == 'worker-stale-identity'
    finally:
        client.close()
