"""Independent scripted style opponent. No blueprint or frozen strategy lookups."""
import hashlib
import json
import os
import sys
from time import perf_counter

from treys import Card, Evaluator

from hu_cfr_reference.blueprint import canonical
from hu_cfr_reference.contracts import legal_action, safe_action, validate

PROVIDER = 'independent-structured-style/1'
EVALUATOR = Evaluator()
RANKS = '23456789TJQKA'


def choose(r):
    valid = {a['kind']: a for a in r['legal']}
    call = valid.get('call', {}).get('amount', 0)
    odds = call / max(1, r['pot'] + call)
    high, low = sorted((RANKS.index(c[0]) + 2 for c in r['ownCards']), reverse=True)
    pair, suited = high == low, r['ownCards'][0][1] == r['ownCards'][1][1]
    token = [PROVIDER, r['seed'], r['handId'], r['sequence'], r['ownCards'], r['board'], r['history']]
    u = (int.from_bytes(hashlib.sha256(canonical(token)).digest()[:8], 'big') >> 11) / (1 << 53)

    def raise_to(target):
        if 'raise' not in valid:
            return None
        return {'kind': 'raise', 'amount': max(valid['raise']['min'], min(valid['raise']['max'], round(target)))}

    if r['street'] == 0:
        strength = min(1.0, (high + low) / 28 + .12 * suited + .25 * pair + .06 * (high == 14))
        raises = [a for a in r['history'] if a['kind'] == 'raise']
        if not raises and r['actor'] == r['dealerSeat']:
            if strength > .55 and 'raise' in valid:
                return raise_to(250)
            if strength > .30 and 'call' in valid:
                return {'kind': 'call'}
            return safe_action(r)
        if not call:
            return raise_to(400) if strength > .65 and 'raise' in valid else {'kind': 'check'}
        if len(raises) >= 2:
            if pair and high >= 12 and 'raise' in valid:
                return raise_to(valid['raise']['max'])
            return {'kind': 'call'} if strength > .75 and odds < .36 else safe_action(r)
        if strength > .88 and 'raise' in valid:
            return raise_to(4 * max(r['bets']))
        if strength > .45 and odds <= .36:
            return {'kind': 'call'}
        return safe_action(r)
    rank = EVALUATOR.evaluate([Card.new(c) for c in r['board']], [Card.new(c) for c in r['ownCards']])
    strength = 1 - rank / 7462
    if not call:
        if strength > .65 and u < .65 and 'raise' in valid:
            return raise_to(r['bets'][r['actor']] + .70 * r['pot'])
        return {'kind': 'check'}
    if strength > .86 and u < .35 and 'raise' in valid:
        return raise_to(r['bets'][r['actor']] + call + .75 * r['pot'])
    return {'kind': 'call'} if strength > max(.35, odds + .17) else safe_action(r)


if __name__ == '__main__':
    print(json.dumps({'ready': True, 'source': PROVIDER, 'contract': 'riverline-bot/2', 'pid': os.getpid()}), flush=True)
    for line in sys.stdin:
        request = {}
        try:
            started = perf_counter()
            request = json.loads(line)
            validate(request)
            action = legal_action(choose(request), request)
            reply = {key: request[key] for key in ('requestId', 'handId', 'revision', 'sequence')}
            reply.update(source=PROVIDER, action=action, elapsedMs=(perf_counter() - started) * 1000,
                         fallback=None, policy={'origin': 'independent-script', 'coreFallback': None})
            print(json.dumps({'ok': True, 'reply': reply}, separators=(',', ':')), flush=True)
        except Exception as error:
            print(json.dumps({'ok': False, 'requestId': request.get('requestId'), 'error': str(error)[:200]}), flush=True)
