"""Complete worst-case river proof. No ranges, future cards or opponent holes."""
from collections import OrderedDict
import importlib
from itertools import combinations
import sys
from time import perf_counter

from hu_cfr_reference.blueprint import DECK
from .contracts import validate
from .base_runtime import Runtime as BaseRuntime
from . import PROVIDER
from .price import PriceProtection


class Guard:
    MAX_ENTRIES = 128
    MAX_BYTES = 262144

    def __init__(self, evaluate):
        self.evaluate = evaluate
        self.cache = OrderedDict()
        self.cache_bytes = 0

    def stats(self):
        return {'entries': len(self.cache), 'accountedBytes': self.cache_bytes,
                'maxEntries': self.MAX_ENTRIES, 'maxBytes': self.MAX_BYTES}

    @staticmethod
    def eligible(request):
        call = next((a for a in request['legal'] if a['kind'] == 'call'), None)
        return (request['originPlayers'] == 2 and request['startingStacks'] == [10000, 10000]
                and request.get('smallBlind') == 50 and request.get('bigBlind') == 100
                and request['street'] == 3 and len(request['board']) == 5
                and request['active'] == [True, True] and call is not None and call['amount'] > 0
                and call['amount'] <= request['stacks'][request['actor']]
                and call['amount'] == max(request['bets']) - request['bets'][request['actor']])

    def prove(self, request, deadline):
        """Definitive losses can stop early. Only all 990 pairs prove nonloss."""
        if not self.eligible(request):
            return {'status': 'ineligible', 'complete': False, 'canLose': None,
                    'opponentCombosChecked': 0, 'minEquity': None, 'lowerBoundCentibb': None}
        key = (tuple(sorted(request['board'])), tuple(sorted(request['ownCards'])))
        cached = self.cache.get(key)
        if cached is not None:
            self.cache.move_to_end(key)
            result = dict(cached)
            result['cached'] = True
        else:
            result = {'status': 'incomplete', 'complete': False, 'canLose': None,
                      'opponentCombosChecked': 0, 'minEquity': None, 'lowerBoundCentibb': None,
                      'cached': False}
            try:
                board = tuple(request['board'])
                visible = set(board) | set(request['ownCards'])
                available = [c for c in DECK if c not in visible]
                if len(available) != 45:
                    raise ValueError('opponent_domain')
                own = self.evaluate(board + tuple(request['ownCards']))
                minimum = 1.0
                for pair in combinations(available, 2):
                    if perf_counter() >= deadline:
                        result['status'] = 'deadline'
                        return result
                    opponent = self.evaluate(board + pair)
                    result['opponentCombosChecked'] += 1
                    if opponent > own:
                        result.update(status='counterexample', complete=False, canLose=True, minEquity=0.0)
                        break
                    if opponent == own:
                        minimum = 0.5
                else:
                    if result['opponentCombosChecked'] != 990:
                        raise ValueError('incomplete_opponent_domain')
                    result.update(status='proved', complete=True, canLose=False, minEquity=minimum)
                # Cache only definitive results; cache contains no identities, seeds, prices or true holes.
                size = (sys.getsizeof(key) + sum(sys.getsizeof(t) + sum(sys.getsizeof(c) for c in t) for t in key)
                        + sys.getsizeof(result) + sum(sys.getsizeof(k) + sys.getsizeof(v) for k, v in result.items()) + 256)
                while self.cache and (len(self.cache) >= self.MAX_ENTRIES or self.cache_bytes + size > self.MAX_BYTES):
                    _, old = self.cache.popitem(last=False)
                    self.cache_bytes -= old.pop('_size')
                stored = dict(result, _size=size)
                self.cache[key] = stored
                self.cache_bytes += size
            except Exception as error:
                result.update(status='error:' + type(error).__name__, complete=False, canLose=None, minEquity=None)
                return result
        result.pop('_size', None)
        call = next(a['amount'] for a in request['legal'] if a['kind'] == 'call')
        if result['minEquity'] is not None:
            result['lowerBoundCentibb'] = ((request['pot'] + call) // 2 - call if result['minEquity'] == .5
                                         else request['pot'] if result['minEquity'] == 1 else -call)
        return result


class Runtime:
    def __init__(self, base):
        self.base = base
        self.blueprint, self.core = base.blueprint, base.core
        poker = importlib.import_module(base.core.policy.__package__ + '.poker')
        self.guard = Guard(poker.evaluate)
        self.price = PriceProtection(self.core)

    def decide(self, request):
        started = perf_counter()
        reply = self.base.decide(request)
        proof = {'status': 'base-not-fold', 'triggered': False, 'complete': False,
                 'canLose': None, 'opponentCombosChecked': 0, 'minEquity': None, 'lowerBoundCentibb': None}
        if reply['action'] == {'kind': 'fold'}:
            if reply['policy']['origin'] == 'legal-safe' or reply['policy']['coreFallback']:
                proof['status'] = 'base-fault'
            else:
                proof.update(self.guard.prove(request, started + request['budgetMs'] / 1000 - .006))
                if proof['complete'] and proof['canLose'] is False and proof['lowerBoundCentibb'] >= 1:
                    reply['action'] = {'kind': 'call'}
                    proof['triggered'] = True
        price = self.price.prove(request, reply['policy']['origin'], reply['policy']['coreFallback'], reply['action'] == {'kind': 'fold'})
        if price['applied']:
            reply['action'] = {'kind': 'call'}
        reply['priceProtection'] = price
        proof['cache'] = self.guard.stats()
        reply.update(source=PROVIDER, guard=proof, elapsedMs=(perf_counter() - started) * 1000)
        return reply

    def probabilities(self, request):
        started = perf_counter()
        distribution, reason, sequence, origin = self.base.probabilities(request)
        if origin != 'legal-safe' and any(a == {'kind': 'fold'} and p > 0 for a, p in distribution):
            proof = self.guard.prove(request, started + request['budgetMs'] / 1000 - .006)
            if proof['status'] == 'deadline' or proof['status'].startswith('error:'):
                raise ValueError('guard-policy-proof-unavailable')
            if proof['complete'] and proof['canLose'] is False and proof['lowerBoundCentibb'] >= 1:
                moved = sum(p for a, p in distribution if a['kind'] in ('fold', 'call'))
                distribution = [(a, p) for a, p in distribution if a['kind'] not in ('fold', 'call')] + [({'kind': 'call'}, moved)]
        price = self.price.prove(request, origin, has_fold=any(a == {'kind': 'fold'} and p > 0 for a, p in distribution))
        if price['applied']:
            moved = sum(p for a, p in distribution if a['kind'] in ('fold', 'call'))
            distribution = [(a, p) for a, p in distribution if a['kind'] not in ('fold', 'call')] + [({'kind': 'call'}, moved)]
        return distribution, reason, sequence, origin

    def bot_ranges(self, observations, board, *, apply_seats=None):
        if type(observations) is not list:
            raise ValueError('invalid_review_observations')
        clean = []
        for entry in observations:
            if type(entry) is not dict:
                raise ValueError('strict_review_entry')
            entry = dict(entry)
            execution = entry.pop('guardExecution', None)
            if execution is not None:
                if type(execution) is not dict or type(execution.get('status')) is not str:
                    raise ValueError('strict_guard_execution')
                if execution['status'] in ('deadline', 'incomplete', 'base-fault') or execution['status'].startswith('error:'):
                    return {'status': 'unavailable', 'reason': 'observed-guard-proof-fault',
                            'rangeOrigin': 'actual-bot-replay-unavailable'}
            clean.append(entry)
        try:
            result = BaseRuntime.bot_ranges(self, clean, board, apply_seats=apply_seats)
        except ValueError as error:
            if str(error) == 'guard-policy-proof-unavailable':
                return {'status': 'unavailable', 'reason': str(error), 'rangeOrigin': 'actual-bot-replay-unavailable'}
            raise
        result['provider'] = PROVIDER
        result['includesTerminalGuard'] = True
        result['includesPreflopPriceProtection'] = True
        return result
