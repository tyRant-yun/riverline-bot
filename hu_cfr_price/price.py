"""Bounded call rescue under a declared fixed preflop all-in reference range.

This is sampled model equity with a conservative sampling margin, not actual
opponent equity, a solver policy, or a numerical proof of profitable play.
"""
from functools import lru_cache
from itertools import combinations
import math
from pathlib import Path

from hu_cfr_reference.blueprint import DECK, hand_class, sha, strict_json
from .observation import effective_observation

MODEL_ID = 'qqplus-ak-uniform/1'
MODEL_SHA = '0343c3b8e643094caf693d9b3d301a57e6e1683b61b7f968a9f94b3507a57271'
FIELDS = {'status', 'applied', 'modelId', 'modelSha256', 'equityEstimate', 'equityLowerBound',
          'requiredEquity', 'contestablePot', 'effectiveCall', 'samples'}
STATUSES = {'not-applicable', 'base-not-fold', 'core-fault', 'price-qualified', 'price-not-qualified'}


@lru_cache(maxsize=1)
def model():
    raw = Path(__file__).with_name('preflop_price_equity.json').read_bytes()
    if sha(raw) != MODEL_SHA:
        raise ValueError('price-model-integrity')
    value = strict_json(raw)
    classes = {hand_class(pair) for pair in combinations(DECK, 2)}
    n = value['samplesPerClass']
    if (value['contract'] != 'riverline-preflop-price-equity/1' or value['modelId'] != MODEL_ID
            or n != 4096 or value['familyAlpha'] != .01 or set(value['classRows']) != classes
            or value['opponentClasses'] != ['AA', 'KK', 'QQ', 'AKs', 'AKo']
            or abs(value['conservativeMargin'] - math.sqrt(math.log(2 * 169 / .01) / (2 * n))) > 1e-15):
        raise ValueError('price-model-contract')
    for row in value['classRows'].values():
        if (set(row) != {'wins', 'ties', 'losses'}
                or any(type(v) is not int or not 0 <= v <= n for v in row.values())
                or sum(row.values()) != n):
            raise ValueError('price-model-row')
    return value


def empty(status):
    return {'status': status, 'applied': False, 'modelId': MODEL_ID, 'modelSha256': MODEL_SHA,
            'equityEstimate': None, 'equityLowerBound': None, 'requiredEquity': None,
            'contestablePot': None, 'effectiveCall': None, 'samples': None}


def quote(request):
    """Shared live/offline applicability and integer effective price calculation."""
    if (request['street'] != 0 or request['board']
            or {a['kind'] for a in request['legal']} != {'fold', 'call'}
            or not request['history']):
        return None
    last = request['history'][-1]
    if last['actor'] == request['actor'] or last['kind'] != 'raise':
        return None
    raw, _ = effective_observation(request)
    if raw.to_call <= 0 or not (request['stacks'][1 - request['actor']] == 0
                               or raw.to_call == raw.your_stack):
        return None
    value = model()
    row = value['classRows'][hand_class(request['ownCards'])]
    estimate = (row['wins'] + .5 * row['ties']) / value['samplesPerClass']
    lower = max(0.0, estimate - value['conservativeMargin'])
    required = raw.to_call / (raw.pot + raw.to_call)
    return {'status': 'price-qualified' if lower >= required else 'price-not-qualified',
            'applied': lower >= required, 'modelId': MODEL_ID, 'modelSha256': MODEL_SHA,
            'equityEstimate': estimate, 'equityLowerBound': lower, 'requiredEquity': required,
            'contestablePot': raw.pot, 'effectiveCall': raw.to_call,
            'samples': value['samplesPerClass']}


class PriceProtection:
    def __init__(self, core):
        self.core = core
        model()  # Fail package startup on missing/corrupt model, never silently use another model.

    def prove(self, request, origin, core_fault=None, has_fold=True):
        if core_fault or origin == 'legal-safe':
            return empty('core-fault')
        if not has_fold:
            return empty('base-not-fold')
        if origin != 'frozen-core':
            return empty('not-applicable')
        result = quote(request)
        if result is None:
            return empty('not-applicable')
        raw, _ = effective_observation(request)
        snapshot = self.core.contracts.capture(raw, request['bigBlind'], request['startingStacks'])
        if snapshot.ledger.status != 'consistent':
            return empty('core-fault')
        return result


def check_protection(value, reply, request):
    if (type(value) is not dict or value.keys() != FIELDS or value['status'] not in STATUSES
            or type(value['applied']) is not bool or value['modelId'] != MODEL_ID
            or value['modelSha256'] != MODEL_SHA):
        raise ValueError('price-protection-contract')
    if value['status'] in ('price-qualified', 'price-not-qualified'):
        expected = quote(request)
        if expected is None or value != expected or reply['policy']['origin'] != 'frozen-core' or reply['policy']['coreFallback']:
            raise ValueError('price-protection-source-or-price')
        if value['applied'] and reply['action'] != {'kind': 'call'}:
            raise ValueError('price-protection-action')
    elif value != empty(value['status']):
        raise ValueError('price-protection-inactive')
    return value
