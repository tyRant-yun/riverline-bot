"""Private effective-game projection; caller's public record is never rewritten.

The frozen SDK cannot represent a capped call against an uncapped raise history.
Project the HU contestable game for that SDK, keeping the declared game separately.
No opponent private information is used. Amounts remain integer street raise-to.
"""
from copy import deepcopy

from .contracts import hu_raw


def effective_observation(request):
    raw = hu_raw(request)
    original = deepcopy(raw.action_history)
    starts = request['startingStacks']
    total_cap = min(starts)
    prior_paid = 0
    phase = 'preflop'
    paid = [0, 0]
    projected = []
    for event in original:
        if event['phase'] != phase:
            # Unmatched chips return at the end of a HU betting street.
            prior_paid += min(paid)
            paid = [0, 0]
            phase = event['phase']
        seat = event['seat']
        out = dict(event)
        if event['action'] in ('post_small_blind', 'post_big_blind', 'raise', 'all_in'):
            out['amount'] = min(event['amount'], max(0, total_cap - prior_paid))
            paid[seat] = max(paid[seat], out['amount'])
        elif event['action'] == 'call':
            paid[seat] = max(paid)
            # SDK call history ignores amount, but keep this private record coherent.
            out['amount'] = paid[seat]
        projected.append(out)

    actor = request['actor']
    bets = request['bets']
    available_to = [request['stacks'][seat] + bets[seat] for seat in (0, 1)]
    cap = min(available_to)
    effective_bets = [min(value, cap) for value in bets]
    uncalled = [bets[seat] - effective_bets[seat] for seat in (0, 1)]
    pot = request['pot'] - sum(uncalled)
    gap = max(bets) - bets[actor]
    expected_call = min(gap, request['stacks'][actor])
    call = next((a for a in request['legal'] if a['kind'] == 'call'), None)
    if ((call is None) != (expected_call == 0)
            or call is not None and call['amount'] not in (gap, expected_call)):
        raise ValueError('effective-observation-call-conflict')
    # Empty current streets have no history entries yet (e.g. first flop action).
    if phase != ('preflop', 'flop', 'turn', 'river')[request['street']]:
        paid = [0, 0]
    if paid != effective_bets or pot < sum(effective_bets):
        raise ValueError('effective-observation-history-conflict')
    effective_stacks = [request['stacks'][seat] + uncalled[seat] for seat in (0, 1)]
    raw.action_history = projected
    raw.pot = pot
    raw.to_call = expected_call
    raw.your_stack = effective_stacks[actor]
    raw.opponent_stacks = [effective_stacks[1 - actor]]
    return raw, {
        'kind': 'hu-effective-game-projection/1',
        'declaredHistory': original,
        'declaredBets': list(bets), 'effectiveBets': effective_bets,
        'uncalledExcess': uncalled, 'declaredPot': request['pot'],
        'contestablePot': pot, 'effectiveCall': expected_call,
        'effectiveStacks': effective_stacks,
    }
