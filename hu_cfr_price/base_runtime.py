"""Exact-tree preflop overlay and explicit immutable-release continuation."""
from collections import Counter
from copy import deepcopy
import hashlib
import math
from time import perf_counter

from . import PROVIDER, BASE_PROVIDER
from hu_cfr_reference.blueprint import DECK, canonical, ledger
from .contracts import legal_action, safe_action, validate


def public_path(request):
    dealer = request['dealerSeat']
    return tuple((1 if e['actor'] == dealer else 0, e['kind'],
                  e['amount'] if e['kind'] == 'raise' else 0)
                 for e in request['history'] if e['street'] == 0)


def random_unit(request, blueprint, path):
    public = {'provider': BASE_PROVIDER, 'treeHash': blueprint.tree_hash,
              'path': path, 'actor': 1 if request['actor'] == request['dealerSeat'] else 0}
    digest = hashlib.sha256(canonical([request['seed'], request['handId'], request['sequence'], public])).digest()
    return (int.from_bytes(digest[:8], 'big') >> 11) / (1 << 53)


class Runtime:
    def __init__(self, blueprint, core):
        self.blueprint, self.core = blueprint, core

    def lookup(self, request):
        if request['smallBlind'] != 50 or request['bigBlind'] != 100:
            return None, None, 'unsupported-blinds', request['sequence']
        if request['startingStacks'] != [10000, 10000]:
            return None, None, 'unsupported-depth', request['sequence']
        path = public_path(request)
        if request['street']:
            return None, None, 'postflop-frozen-core', len(path)
        actor = 1 if request['actor'] == request['dealerSeat'] else 0
        contributions, expected_actor = ledger(path)
        actual_bets = [contributions[1], contributions[0]] if request['dealerSeat'] == 0 else list(contributions)
        if (expected_actor != actor or request['bets'] != actual_bets
                or request['pot'] != sum(actual_bets)
                or request['stacks'] != [10000 - b for b in actual_bets]):
            raise ValueError('public_prefix_chip_ledger_conflict')
        node = self.blueprint.nodes.get(path)
        if node is None:
            first = next((i for i in range(len(path) + 1) if path[:i] not in self.blueprint.nodes), len(path))
            return None, None, 'off-tree', first
        if node.actor != actor:
            raise ValueError('public_actor_conflicts_with_blueprint')
        expected_bets = [node.bets[1], node.bets[0]] if request['dealerSeat'] == 0 else list(node.bets)
        if (request['bets'] != expected_bets or request['pot'] != sum(expected_bets)
                or request['stacks'] != [10000 - b for b in expected_bets]):
            raise ValueError('public_prefix_chip_ledger_conflict')
        amount = max(expected_bets) - expected_bets[request['actor']]
        call = next((a for a in request['legal'] if a['kind'] == 'call'), None)
        if bool(call) != (amount > 0) or (call and call['amount'] != amount):
            raise ValueError('public_call_price_conflict')
        for kind, target in node.actions:
            menu = next((a for a in request['legal'] if a['kind'] == kind), None)
            if menu is None or (kind == 'raise' and not menu['min'] <= target <= menu['max']):
                return node, None, 'source-menu-not-legal', request['sequence']
        weights, reason = self.blueprint.distribution(node, request['ownCards'])
        return node, weights, reason, request['sequence']

    def probabilities(self, request):
        validate(request)
        node, weights, reason, sequence = self.lookup(request)
        if request['budgetMs'] < 5:
            return [(safe_action(request), 1.0)], 'low-budget', sequence, 'legal-safe'
        if reason:
            result, core_reason = self.core.probabilities(request)
            if core_reason:
                raise ValueError('frozen-policy-replay-unavailable')
            return result, reason, sequence, 'frozen-core'
        return [({'kind': kind, **({'amount': target} if kind == 'raise' else {})}, probability)
                for (kind, target), probability in zip(node.actions, weights)], None, sequence, 'cfr-preflop'

    def decide(self, request):
        started = perf_counter()
        validate(request)
        node, weights, reason, sequence = self.lookup(request)
        if request['budgetMs'] < 5:
            sequence = request['sequence']
            reason, origin, action, core_reason = 'low-budget', 'legal-safe', safe_action(request), None
        elif reason:
            action, core_reason = self.core.decide(request)
            origin = 'frozen-core'
        else:
            value, cumulative, chosen = random_unit(request, self.blueprint, node.path), 0.0, len(node.actions) - 1
            for index, probability in enumerate(weights):
                cumulative += probability
                if value < cumulative:
                    chosen = index
                    break
            kind, target = node.actions[chosen]
            action = {'kind': kind, **({'amount': target} if kind == 'raise' else {})}
            origin, core_reason = 'cfr-preflop', None
        legal_action(action, request)
        return {'requestId': request['requestId'], 'handId': request['handId'],
                'revision': request['revision'], 'sequence': request['sequence'],
                'source': PROVIDER, 'action': action, 'elapsedMs': (perf_counter() - started) * 1000,
                'fallback': reason, 'policy': {'origin': origin, 'blueprintId': self.blueprint.id,
                'blueprintSha256': self.blueprint.file_sha, 'treeHash': self.blueprint.tree_hash,
                'sourceSha256': self.blueprint.source['sha256'],
                'nodeOffset': node.offset if node is not None else None, 'coreFallback': core_reason},
                'switchPoint': {'sequence': sequence,
                                'street': 1 if reason == 'postflop-frozen-core' else request['street'],
                                'reason': reason} if reason else None}

    def bot_ranges(self, observations, board, *, apply_seats=None):
        """Actual Bot probability factors, integrating private random draws, never real holes."""
        if (type(board) is not list or len(board) not in (0, 3, 4, 5)
                or len(set(board)) != len(board) or any(c not in DECK for c in board)):
            raise ValueError('invalid_review_board')
        if type(observations) is not list or len(observations) > 64:
            raise ValueError('invalid_review_observations')
        if apply_seats is not None and (type(apply_seats) is not list or not apply_seats or any(type(v) is not int or v not in (0, 1) for v in apply_seats) or len(set(apply_seats)) != len(apply_seats)):
            raise ValueError('invalid_apply_seats')
        factors = [[1.0] * 1326, [1.0] * 1326]
        snapshots = []
        # Historical snapshots must never use cards revealed after that decision.
        factors = [[1.0] * 1326 for _ in range(2)]
        def snapshot(current, applied):
            snapshots.append({'sequence': current['sequence'], 'actor': current['actor'], 'applied': applied,
                              'weightsBB_SB': [[0.0 if combo[:2] in current['board'] or combo[2:] in current['board'] else weight
                                                for combo, weight in zip(self.blueprint.combo_order, f)] for f in factors]})
        origins = Counter()
        previous, accumulated = None, []
        for index, entry in enumerate(observations):
            if (type(entry) is not dict or not {'request', 'action'} <= entry.keys()
                    or not entry.keys() <= {'request', 'action', 'execution'}):
                raise ValueError('strict_review_entry')
            execution = entry.get('execution')
            if execution is not None:
                if (type(execution) is not dict or execution.keys() != {'origin', 'coreFallback', 'fallback'}):
                    raise ValueError('strict_review_execution')
                if execution['coreFallback'] or (execution['origin'] == 'legal-safe' and execution['fallback'] != 'low-budget'):
                    return {'status': 'unavailable', 'reason': 'observed-runtime-fault',
                            'rangeOrigin': 'actual-bot-replay-unavailable'}
            public = entry['request']
            if 'ownCards' in public:
                raise ValueError('review_must_not_contain_real_private_cards')
            current = deepcopy(public)
            if current['board'] != board[:len(current['board'])]:
                raise ValueError('review_board_prefix_conflict')
            signature = lambda events: [(e['actor'], e['kind'], e['street'],
                                          e.get('amount') if e['kind'] == 'raise' else None) for e in events]
            if current['sequence'] != index or signature(current['history']) != signature(accumulated):
                raise ValueError('review_requires_complete_public_prefix')
            if previous and any(current[k] != previous[k] for k in ('handId', 'sessionId', 'dealerSeat', 'startingStacks', 'smallBlind', 'bigBlind')):
                raise ValueError('review_history_not_monotonic')
            previous = current
            actor = 1 if current['actor'] == current['dealerSeat'] else 0
            validate({**current, 'ownCards': next([c[:2], c[2:]] for c in self.blueprint.combo_order if c[:2] not in current['board'] and c[2:] not in current['board'])})
            legal_action(entry['action'], current)
            if apply_seats is not None and current['actor'] not in apply_seats:
                snapshot(current, False)
                accumulated.append({'actor': current['actor'], 'street': current['street'], **entry['action']})
                continue
            for ci, combo in enumerate(self.blueprint.combo_order):
                cards = [combo[:2], combo[2:]]
                if any(c in current['board'] for c in cards):
                    factors[actor][ci] = 0.0
                    continue
                request = {**current, 'ownCards': cards}
                try:
                    distribution, _, _, origin = self.probabilities(request)
                except ValueError as error:
                    if str(error) == 'frozen-policy-replay-unavailable' or str(error).startswith('effective-observation-'):
                        return {'status': 'unavailable', 'reason': str(error), 'rangeOrigin': 'actual-bot-replay-unavailable'}
                    raise
                legal_action(entry['action'], request)
                mass = math.fsum(p for action, p in distribution if action == entry['action'])
                factors[actor][ci] *= mass
                origins[origin] += 1
            snapshot(current, True)
            accumulated.append({'actor': current['actor'], 'street': current['street'], **entry['action']})
        for ci, combo in enumerate(self.blueprint.combo_order):
            if combo[:2] in board or combo[2:] in board:
                factors[0][ci] = factors[1][ci] = 0.0
        return {'status': 'candidate' if all(any(w > 0 for w in f) for f in factors) else 'zero-reach',
                'provider': PROVIDER, 'appliedPhysicalSeats': apply_seats, 'rangeOrigin': 'actual-bot-policy-probabilities',
                'prior': 'uniform-physical-combos', 'comboOrder': self.blueprint.combo_order,
                'factorsBB_SB': factors, 'snapshots': snapshots, 'originDecisionCounts': dict(origins),
                'includesFrozenContinuation': bool(origins.get('frozen-core')),
                'assumesNoUnreportedRuntimeFaults': True,
                'privateRandomnessIntegrated': True,
                'jointBlockersApplied': False, 'conditionedOnRealPrivateCards': False}
