"""Strict bot/2 observation boundary. No answers, other holes or future cards."""
from types import SimpleNamespace
from uuid import UUID
import math

from . import PROVIDER

from hu_cfr_reference.blueprint import DECK

FIELDS = frozenset('''contract requestId handId sessionId revision sequence playerId
originPlayers actor dealerSeat street ownCards board stacks startingStacks bets active pot
smallBlind bigBlind handIndex history legal seed budgetMs'''.split())
PHASES = ('preflop', 'flop', 'turn', 'river')


def integer(value, low=0, high=1000000):
    return type(value) is int and low <= value <= high


def validate(request):
    if type(request) is not dict or request.keys() != FIELDS or request['contract'] != 'riverline-bot/2':
        raise ValueError('strict_bot2_fields_required')
    for key in ('requestId', 'handId', 'sessionId'):
        if type(request[key]) is not str or str(UUID(request[key])) != request[key]:
            raise ValueError('invalid_identity')
    for key, limit in (('playerId', 100), ('seed', 128)):
        if type(request[key]) is not str or not 1 <= len(request[key]) <= limit:
            raise ValueError('invalid_identity')
    for key in ('revision', 'sequence', 'actor', 'dealerSeat', 'street', 'pot', 'handIndex',
                'budgetMs', 'smallBlind', 'bigBlind', 'originPlayers'):
        if not integer(request[key]):
            raise ValueError('invalid_integer')
    if request['originPlayers'] != 2 or request['actor'] not in (0, 1) or request['dealerSeat'] not in (0, 1):
        raise ValueError('native_HU_only')
    if (request['street'] not in range(4) or not 2 <= request['bigBlind'] <= 20000 or 2 * request['smallBlind'] != request['bigBlind']
            or not 1 <= request['budgetMs'] <= 1000 or request['handIndex'] < 1):
        raise ValueError('unsupported_rules_or_budget')
    for key in ('stacks', 'startingStacks', 'bets'):
        if type(request[key]) is not list or len(request[key]) != 2 or not all(integer(v) for v in request[key]):
            raise ValueError('invalid_public_amounts')
    if (min(request['startingStacks']) <= 0
            or sum(request['startingStacks']) != sum(request['stacks']) + request['pot']
            or sum(request['bets']) > request['pot']):
        raise ValueError('public_chip_ledger_conflict')
    if (type(request['active']) is not list or len(request['active']) != 2
            or any(type(v) is not bool for v in request['active'])
            or not all(request['active']) or request['stacks'][request['actor']] <= 0):
        raise ValueError('invalid_active_actor')
    if type(request['ownCards']) is not list or type(request['board']) is not list:
        raise ValueError('invalid_visible_cards')
    cards = request['ownCards'] + request['board']
    if (len(request['ownCards']) != 2 or len(request['board']) != (0, 3, 4, 5)[request['street']]
            or any(type(c) is not str or c not in DECK for c in cards) or len(set(cards)) != len(cards)):
        raise ValueError('invalid_visible_cards')
    history = request['history']
    if type(history) is not list or len(history) > 300 or request['sequence'] != len(history):
        raise ValueError('invalid_public_sequence')
    previous = 0
    for event in history:
        if (type(event) is not dict or not {'actor', 'kind', 'street'} <= event.keys()
                or not event.keys() <= {'actor', 'kind', 'street', 'amount'}
                or not integer(event['actor'], 0, 1) or not integer(event['street'], previous, request['street'])
                or event['kind'] not in ('check', 'call', 'fold', 'raise')):
            raise ValueError('invalid_public_history')
        if ('amount' in event and not integer(event['amount'])) or (event['kind'] == 'raise' and 'amount' not in event):
            raise ValueError('invalid_history_amount')
        previous = event['street']
    legal = request['legal']
    if type(legal) is not list or not 1 <= len(legal) <= 4:
        raise ValueError('invalid_legal_menu')
    for action in legal:
        if type(action) is not dict or action.get('kind') not in ('check', 'call', 'fold', 'raise'):
            raise ValueError('invalid_legal_menu')
        if action['kind'] == 'raise':
            if action.keys() != {'kind', 'min', 'max'} or not integer(action['min']) or not integer(action['max']) or action['min'] > action['max']:
                raise ValueError('invalid_raise_bounds')
        elif (not action.keys() <= {'kind', 'amount'}
              or ('amount' in action and not integer(action['amount']))
              or (action['kind'] == 'call' and 'amount' not in action)):
            raise ValueError('invalid_legal_action')
    if len({a['kind'] for a in legal}) != len(legal):
        raise ValueError('duplicate_legal_kind')
    return request


def hu_raw(request):
    history = [{'phase': 'preflop', 'seat': request['dealerSeat'], 'action': 'post_small_blind', 'amount': min(request['smallBlind'], request['startingStacks'][request['dealerSeat']])},
               {'phase': 'preflop', 'seat': 1 - request['dealerSeat'], 'action': 'post_big_blind', 'amount': min(request['bigBlind'], request['startingStacks'][1 - request['dealerSeat']])}]
    history += [{'phase': PHASES[e['street']], 'seat': e['actor'], 'action': e['kind'],
                 'amount': e.get('amount', 0)} for e in request['history']]
    actor = request['actor']
    call = next((a for a in request['legal'] if a['kind'] == 'call'), None)
    raise_ = next((a for a in request['legal'] if a['kind'] == 'raise'), None)
    return SimpleNamespace(action_history=history, phase=PHASES[request['street']], your_seat=actor,
                           dealer_seat=request['dealerSeat'], hand_number=request['handIndex'],
                           round_id=request['handId'], hole_cards=request['ownCards'], board=request['board'],
                           pot=request['pot'], your_stack=request['stacks'][actor],
                           opponent_stacks=[request['stacks'][1 - actor]],
                           to_call=call['amount'] if call else 0,
                           min_raise=raise_['min'] if raise_ else 0, max_raise=raise_['max'] if raise_ else 0,
                           valid_actions=[a['kind'] for a in request['legal']])


def legal_action(action, request):
    menu = next((a for a in request['legal'] if a['kind'] == action.get('kind')), None)
    if menu is None or (action['kind'] != 'raise' and action.keys() != {'kind'}):
        raise ValueError('illegal_proposal')
    if action['kind'] == 'raise' and (action.keys() != {'kind', 'amount'}
            or not integer(action['amount'], menu['min'], menu['max'])):
        raise ValueError('illegal_raise_to')
    return action


def safe_action(request):
    for kind in ('check', 'fold', 'call', 'raise'):
        match = next((a for a in request['legal'] if a['kind'] == kind), None)
        if match:
            return {'kind': kind, **({'amount': match['min']} if kind == 'raise' else {})}
    raise ValueError('no_legal_safe_action')


def validate_reply(reply, request, ready):
    fields = {'requestId', 'handId', 'revision', 'sequence', 'source', 'action', 'elapsedMs',
              'fallback', 'policy', 'switchPoint'}
    if type(reply) is not dict or reply.keys() != fields:
        raise ValueError('worker-reply-fields')
    if reply['source'] != PROVIDER or any(type(reply[key]) is not type(request[key]) or reply[key] != request[key]
                                          for key in ('requestId', 'handId', 'revision', 'sequence')):
        raise ValueError('worker-stale-identity')
    if type(reply['elapsedMs']) not in (int, float) or not math.isfinite(reply['elapsedMs']) or reply['elapsedMs'] < 0:
        raise ValueError('worker-invalid-timing')
    if reply['fallback'] is not None and (type(reply['fallback']) is not str or not 1 <= len(reply['fallback']) <= 240):
        raise ValueError('worker-invalid-fallback')
    policy = reply['policy']
    if (type(policy) is not dict or policy.keys() != {'origin', 'blueprintId', 'blueprintSha256', 'treeHash',
                                                   'sourceSha256', 'nodeOffset', 'coreFallback'}
            or policy['origin'] not in ('cfr-preflop', 'frozen-core', 'legal-safe')):
        raise ValueError('worker-policy-contract')
    for key, ready_key in (('blueprintId', 'scenarioId'), ('blueprintSha256', 'blueprintSha256'),
                           ('treeHash', 'treeHash'), ('sourceSha256', 'sourceSha256')):
        if policy[key] != ready[ready_key]:
            raise ValueError('worker-policy-source-mismatch')
    if policy['nodeOffset'] is not None and not integer(policy['nodeOffset'], 0, 536870912):
        raise ValueError('worker-invalid-node')
    if policy['coreFallback'] is not None and type(policy['coreFallback']) is not str:
        raise ValueError('worker-invalid-core-fallback')
    switch = reply['switchPoint']
    if reply['fallback'] is None:
        if switch is not None or policy['origin'] != 'cfr-preflop' or policy['nodeOffset'] is None:
            raise ValueError('worker-origin-fallback-conflict')
    elif (type(switch) is not dict or switch.keys() != {'sequence', 'street', 'reason'}
          or switch['reason'] != reply['fallback'] or not integer(switch['sequence'], 0, request['sequence'])
          or not integer(switch['street'], 0, request['street'])):
        raise ValueError('worker-invalid-switch-point')
    legal_action(reply['action'], request)
    return reply
