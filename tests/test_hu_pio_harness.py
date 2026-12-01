"""Independent behavior checks of the B01 driver, not strategy-strength tests."""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from time import perf_counter

import pytest

from lab.hu_pio_v1.baseline import SOURCE, deck_for, execute, read, verify_identity
from lab.hu_pio_v1.harness import (DECK, PROVIDER, REQUEST_FIELDS, JsonProcess,
                                   ProductBot, ProtocolError, Rules, observation,
                                   play_hand, validate_action)

PRODUCT = Path(os.environ.get('RIVERLINE_PRODUCT_ROOT', 'E:/poker_coach'))


@pytest.fixture
def rules():
    value = Rules(PRODUCT)
    try:
        yield value
    finally:
        value.close()


@pytest.fixture
def bot():
    value = ProductBot(PRODUCT)
    try:
        yield value
    finally:
        value.close()


def arranged(holes, board):
    slots = dict(zip((0, 1, 2, 3, 5, 6, 7, 9, 11), holes[0] + holes[1] + board))
    rest = iter(c for c in DECK if c not in slots.values())
    return [slots[i] if i in slots else next(rest) for i in range(52)]


@pytest.mark.parametrize('dealer', [0, 1])
def test_physical_button_own_cards_blinds_and_fold_payoffs(rules, dealer):
    deck = list(DECK)
    state = rules.replay(deck, dealer=dealer)
    assert state['actor'] == dealer
    assert state['holes'] == [deck[:2], deck[2:4]]
    assert state['bets'][dealer] == 50 and state['bets'][1 - dealer] == 100
    request = observation(state, dealer=dealer)
    assert request['ownCards'] == deck[2 * dealer:2 * dealer + 2]
    end = rules.replay(deck, [{'actor': dealer, 'kind': 'fold'}], dealer=dealer)
    assert end['complete'] and end['stacks'][dealer] == 9950
    assert end['payoffs'][dealer] == -50 and end['payoffs'][1 - dealer] == 50


def test_limp_check_all_streets_and_exact_shared_board_split(rules):
    board = ['Ts', 'Js', 'Qs', 'Ks', 'As']
    deck = arranged([['2c', '3d'], ['4c', '5d']], board)
    actions = [{'actor': 1, 'kind': 'call'}, {'actor': 0, 'kind': 'check'}]
    for street in (1, 2, 3):
        state = rules.replay(deck, actions)
        assert state['street'] == street and state['actor'] == 0
        assert state['board'] == board[:street + 2]
        actions.extend([{'actor': 0, 'kind': 'check'}, {'actor': 1, 'kind': 'check'}])
    end = rules.replay(deck, actions)
    assert end['complete'] and end['payoffs'] == [0, 0]
    assert end['stacks'] == [10000, 10000]


def test_short_all_in_does_not_reopen_and_uncalled_overbet_is_returned(rules):
    starts = (10000, 250)
    prefix = [{'actor': 1, 'kind': 'call'}, {'actor': 0, 'kind': 'raise', 'amount': 200},
              {'actor': 1, 'kind': 'raise', 'amount': 250}]
    state = rules.replay(list(DECK), prefix, starts=starts)
    assert state['actor'] == 0 and not any(a['kind'] == 'raise' for a in state['legal'])
    assert next(a['amount'] for a in state['legal'] if a['kind'] == 'call') == 50
    end = rules.replay(list(DECK), prefix + [{'actor': 0, 'kind': 'call'}], starts=starts)
    assert end['complete'] and sum(end['stacks']) == 10250
    assert all(abs(p) <= 250 for p in end['payoffs'])
    overbet = [{'actor': 1, 'kind': 'call'}, {'actor': 0, 'kind': 'raise', 'amount': 10000},
               {'actor': 1, 'kind': 'call'}]
    returned = rules.replay(list(DECK), overbet, starts=starts)
    assert returned['complete'] and abs(returned['payoffs'][0]) <= 250
    assert returned['stacks'][0] >= 9750  # unmatched 9750 cannot be lost


def test_rule_authority_rejects_wrong_actor_and_illegal_raise(rules):
    with pytest.raises(ProtocolError, match='current actor'):
        rules.replay(list(DECK), [{'actor': 0, 'kind': 'fold'}])
    # The protocol is poisoned after failure; use a new process, never stale frames.
    assert rules.process.closed
    second = Rules(PRODUCT)
    try:
        with pytest.raises(ProtocolError):
            second.replay(list(DECK), [{'actor': 1, 'kind': 'raise', 'amount': 150}])
    finally:
        second.close()


def test_observation_really_excludes_other_holes_future_answers_and_aliases(rules):
    first = rules.replay(list(DECK))
    changed_deck = deck_for(first['holes'][1], 1)
    changed_deck[:2] = list(reversed(changed_deck[:2]))
    changed_deck[4:] = list(reversed(changed_deck[4:]))
    second = rules.replay(changed_deck)
    second['answer'] = {'actionEV': [1000]}
    second['futureBoard'] = changed_deck[5:8]
    a, b = observation(first), observation(second)
    assert set(a) == REQUEST_FIELDS and a == b
    a['history'].append({'actor': 0, 'kind': 'fold', 'street': 0})
    assert first['events'] == []  # request is a detached projection


def test_actual_product_parent_three_bb_and_repeatability(rules, bot):
    deck = deck_for(['As', 'Ah'], 0)
    view = rules.replay(deck, [{'actor': 1, 'kind': 'raise', 'amount': 300}])
    request = observation(view)
    reply = bot.decide(request)
    assert reply['executed'] == PROVIDER and not reply.get('fallback')
    assert reply['action'] == {'kind': 'raise', 'amount': 700}
    assert bot.decide(request)['action'] == reply['action']


@pytest.mark.parametrize('field', ['opponentCards', 'deck', 'answer'])
def test_actual_product_contract_rejects_leaked_fields(rules, bot, field):
    request = observation(rules.replay(list(DECK)))
    request[field] = ['Ac', 'Ad']
    with pytest.raises(ProtocolError, match='remote_error'):
        bot.decide(request)


def test_real_worker_completes_whole_hand_in_both_physical_rotations(rules, bot):
    deck = arranged([['Ah', 'Ad'], ['Kh', 'Kd']], ['2c', '7d', '9s', 'Jc', '3h'])
    for dealer in (0, 1):
        hand = play_hand(rules, bot, deck, dealer=dealer, hand_key=f'whole-{dealer}',
                         passive_seat=1 - dealer)
        assert sum(hand['payoffs']) == 0 and sum(hand['stacks']) == 20000
        actual = [d for d in hand['decisions'] if d['reply']['executed'] == PROVIDER]
        assert actual and not any(d['reply'].get('fallback') for d in actual)
        assert {d['street'] for d in hand['decisions']} == {0, 1, 2, 3}


@pytest.mark.parametrize('body,reason', [
    ("print('not-json',flush=True)", 'Expecting value'),
    ("print(json.dumps({'id':999,'ok':True,'result':{}}),flush=True)", 'response_identity'),
    ("print(json.dumps({'id':1,'ok':True}),flush=True)", 'missing_result'),
    ("sys.exit(2)", 'process_closed'),
    ("time.sleep(2);print(json.dumps({'id':1,'ok':True,'result':{}}),flush=True)",
     'process_deadline'),
])
def test_process_faults_are_bounded_poisoned_and_never_reused(body, reason):
    code = 'import json,sys,time\nsys.stdin.readline()\n' + body
    process = JsonProcess([sys.executable, '-B', '-u', '-c', code], SOURCE, timeout=.2)
    started = perf_counter()
    try:
        with pytest.raises(ProtocolError, match=reason):
            process.call({'request': {}})
        assert perf_counter() - started < 4
        assert process.closed and process.child.poll() is not None
        with pytest.raises(ProtocolError, match='already_closed'):
            process.call({'request': {}})
    finally:
        process.close()


def test_invalid_actions_are_rejected_before_rule_mutation():
    legal = [{'kind': 'call', 'amount': 50}, {'kind': 'raise', 'min': 200, 'max': 10000}]
    for action in ({'kind': 'fold'}, {'kind': 'raise', 'amount': 199},
                   {'kind': 'raise', 'amount': 200.0}, {'kind': 'call', 'amount': 50}):
        with pytest.raises(ProtocolError):
            validate_action(action, legal)


def test_package_tampering_and_output_reuse_fail_closed(tmp_path):
    spec_path = SOURCE / 'lab/hu_pio_v1/specs/baseline.json'
    spec = read(spec_path)
    broken = deepcopy(spec)
    broken['coreHashes']['hu_bot/poker.py'] = '0' * 64
    with pytest.raises(ValueError, match='frozen_core_changed'):
        verify_identity(broken)
    drift = deepcopy(spec)
    drift['productArtifactHashes']['runtime/bots/registry.ts'] = '0' * 64
    with pytest.raises(ValueError, match='product_driver_changed'):
        verify_identity(drift)
    with pytest.raises(ValueError, match='declared isolated'):
        execute('coverage', spec_path,
                PRODUCT / spec['outputRoot'] / '..' / 'forbidden-outside-runs')
    # An existing output must be rejected even before any input is touched.
    local = dict(spec, outputRoot=str(tmp_path), productRoot=str(PRODUCT))
    file = tmp_path / 'spec.json'
    file.write_text(json.dumps(local), encoding='utf-8')
    occupied = tmp_path / 'existing'
    occupied.mkdir()
    with pytest.raises(FileExistsError):
        execute('coverage', file, occupied)
