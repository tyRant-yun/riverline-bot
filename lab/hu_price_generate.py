"""Offline deterministic sampling artifact, not a solver or actual opponent model."""
import hashlib
from itertools import combinations
import json
import math
from pathlib import Path
import random

from treys import Card, Evaluator
from hu_cfr_reference.blueprint import DECK, hand_class


def generate(samples=4096):
    classes = sorted({hand_class(pair) for pair in combinations(DECK, 2)})
    opponents = [pair for pair in combinations(DECK, 2)
                 if hand_class(pair) in ('AA', 'KK', 'QQ', 'AKs', 'AKo')]
    evaluator = Evaluator()
    rows = {}
    for name in classes:
        own = (name[0] + 's', name[1] + ('s' if name.endswith('s') else 'h'))
        possible = [pair for pair in opponents if not set(pair) & set(own)]
        encoded = {card: Card.new(card) for card in DECK}
        own_encoded = [encoded[card] for card in own]
        rng = random.Random(int.from_bytes(hashlib.sha256(('qqplus-ak-uniform/1:' + name).encode()).digest(), 'big'))
        wins = ties = 0
        for _ in range(samples):
            opponent = rng.choice(possible)
            remaining = [card for card in DECK if card not in own and card not in opponent]
            board = [encoded[card] for card in rng.sample(remaining, 5)]
            a = evaluator.evaluate(board, own_encoded)
            b = evaluator.evaluate(board, [encoded[card] for card in opponent])
            wins += a < b
            ties += a == b
        rows[name] = {'wins': wins, 'ties': ties, 'losses': samples - wins - ties}
    return {'contract': 'riverline-preflop-price-equity/1', 'modelId': 'qqplus-ak-uniform/1',
            'opponentClasses': ['AA', 'KK', 'QQ', 'AKs', 'AKo'],
            'opponentPrior': 'uniform-unblocked-physical-combos',
            'boardPrior': 'uniform-without-replacement-five-public-cards',
            'sampling': 'python-random-sha256-per-class-seed/1', 'evaluator': 'treys/0.1.8',
            'samplesPerClass': samples, 'familyAlpha': .01,
            'conservativeMargin': math.sqrt(math.log(2 * len(classes) / .01) / (2 * samples)),
            'interpretation': 'finite-sampling reference equity; fixed range assumption, not actual opponent EV or GTO',
            'classRows': rows}


if __name__ == '__main__':
    path = Path(__file__).resolve().parents[1] / 'hu_cfr_price/preflop_price_equity.json'
    with path.open('x', encoding='utf8', newline='\n') as stream:
        json.dump(generate(), stream, sort_keys=True, separators=(',', ':'))
        stream.write('\n')
    print(hashlib.sha256(path.read_bytes()).hexdigest())
