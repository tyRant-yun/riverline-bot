from time import perf_counter
from types import SimpleNamespace

from hu_cfr_guard.runtime import Guard, Runtime
from submission.hu_bot.poker import evaluate


def request():
    return {'originPlayers': 2, 'startingStacks': [10000, 10000], 'street': 3,
            'board': ['Ah', 'Kh', 'Qh', 'Jh', 'Th'], 'ownCards': ['2c', '3d'],
            'actor': 1, 'active': [True, True], 'bets': [1000, 0], 'stacks': [8900, 9900],
            'pot': 1200, 'legal': [{'kind': 'fold'}, {'kind': 'call', 'amount': 1000}], 'budgetMs': 100}


def test_full_domain_and_current_price_not_cached():
    guard = Guard(evaluate)
    r = request()
    proof = guard.prove(r, perf_counter() + 2)
    assert proof['complete'] and proof['opponentCombosChecked'] == 990
    assert proof['minEquity'] == .5 and proof['lowerBoundCentibb'] == 100
    r['pot'] = 1000
    cached = guard.prove(r, perf_counter() + 2)
    assert cached['cached'] and cached['lowerBoundCentibb'] == 0


def test_deadline_and_evaluator_failure_never_prove():
    guard = Guard(evaluate)
    proof = guard.prove(request(), perf_counter() - 1)
    assert not proof['complete'] and proof['canLose'] is None and not guard.cache
    def fail(cards):
        raise ValueError('injected')
    proof = Guard(fail).prove(request(), perf_counter() + 2)
    assert proof['status'] == 'error:ValueError' and not proof['complete']


def test_loss_counterexample_and_ineligible_depth():
    r = request(); r['board'] = ['2h', '3d', '4s', '5c', '9h']; r['ownCards'] = ['7c', '8d']
    proof = Guard(evaluate).prove(r, perf_counter() + 2)
    assert proof['canLose'] and not proof['complete'] and proof['lowerBoundCentibb'] == -1000
    r['startingStacks'] = [5000, 5000]
    assert Guard(evaluate).prove(r, perf_counter() + 2)['status'] == 'ineligible'


def test_partial_enumeration_not_a_proof():
    guard = Guard(evaluate)
    count = 0
    def slow(cards):
        nonlocal count
        count += 1
        if count == 4:
            raise RuntimeError('interrupted after nonlosing prefixes')
        return (8, 14)
    guard.evaluate = slow
    p = guard.prove(request(), perf_counter() + 2)
    assert not p['complete'] and p['canLose'] is None and not guard.cache


def test_wrapper_does_not_change_nonfold_and_offline_moves_fold_mass():
    class Base:
        blueprint = None
        core = SimpleNamespace(policy=SimpleNamespace(__package__='submission.hu_bot'))
        action = {'kind': 'raise', 'amount': 2000}
        def decide(self, r):
            return {'action': dict(self.action), 'policy': {'origin': 'frozen-core', 'coreFallback': None}}
        def probabilities(self, r):
            return [(dict(self.action), 1.0)], 'postflop-frozen-core', 2, 'frozen-core'
    base = Base(); runtime = Runtime(base)
    assert runtime.decide(request())['action'] == base.action
    base.action = {'kind': 'fold'}
    assert runtime.decide(request())['action'] == {'kind': 'call'}
    assert runtime.probabilities(request())[0] == [({'kind': 'call'}, 1.0)]
    assert runtime.bot_ranges([{'guardExecution': {'status': 'deadline'}}], [])['status'] == 'unavailable'


def test_lru_bounded():
    guard = Guard(lambda cards: (8, 14))
    guard.MAX_ENTRIES = 2
    for hole in (['2c', '3d'], ['2d', '3c'], ['4d', '5c']):
        r = request(); r['ownCards'] = hole
        guard.prove(r, perf_counter() + 2)
    assert len(guard.cache) == 2 and guard.cache_bytes <= guard.MAX_BYTES


def test_low_budget_probability_stays_legal_safe():
    class Base:
        blueprint = None
        core = SimpleNamespace(policy=SimpleNamespace(__package__='submission.hu_bot'))
        def probabilities(self, r):
            return [({'kind': 'fold'}, 1.0)], 'low-budget', 7, 'legal-safe'
    runtime = Runtime(Base())
    assert runtime.probabilities(request())[0] == [({'kind': 'fold'}, 1.0)]
