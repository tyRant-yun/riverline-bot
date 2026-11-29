"""Pure card primitives derived from the owner's frozen poker.py; no HU strategy.

Origin and original byte hash are recorded in data/source-v0.json.
Larger evaluator tuple wins; personal_strong is an uncalibrated reference feature.
"""

from collections import Counter
from itertools import combinations

RANKS = "23456789TJQKA"


def straight_high(ranks):
    ranks = set(ranks)
    if 14 in ranks:
        ranks.add(1)
    for high in range(14, 4, -1):
        if all(r in ranks for r in range(high - 4, high + 1)):
            return high
    return 0


def evaluate(cards):
    if not 5 <= len(cards) <= 7:
        raise ValueError("Evaluator expects 5–7 cards")
    ranks = [RANKS.index(c[0]) + 2 for c in cards]
    counts = Counter(ranks)
    suits = {}
    for c, r in zip(cards, ranks):
        suits.setdefault(c[1], []).append(r)
    flush = next((sorted(rs, reverse=True) for rs in suits.values() if len(rs) >= 5), [])
    if flush and (high := straight_high(flush)):
        return (8, high)
    groups = sorted(((n, r) for r, n in counts.items()), reverse=True)
    if groups[0][0] == 4:
        q = groups[0][1]
        return (7, q, max(r for r in ranks if r != q))
    trips = sorted((r for r, n in counts.items() if n >= 3), reverse=True)
    pairs = sorted((r for r, n in counts.items() if n >= 2), reverse=True)
    if trips and any(p != trips[0] for p in pairs):
        return (6, trips[0], max(p for p in pairs if p != trips[0]))
    if flush:
        return (5, *flush[:5])
    if high := straight_high(ranks):
        return (4, high)
    if trips:
        return (3, trips[0], *sorted((r for r in counts if r != trips[0]), reverse=True)[:2])
    if len(pairs) >= 2:
        return (2, *pairs[:2], max(r for r in ranks if r not in pairs[:2]))
    if pairs:
        return (1, pairs[0], *sorted((r for r in counts if r != pairs[0]), reverse=True)[:3])
    return (0, *sorted(counts, reverse=True)[:5])


def hand_class(cards):
    a, b = sorted(cards, key=lambda c: RANKS.index(c[0]), reverse=True)
    return a[0] + b[0] + ("" if a[0] == b[0] else "s" if a[1] == b[1] else "o")


def personal_strong(hole, board):
    rank = evaluate(tuple(hole) + tuple(board))
    category = rank[0]
    if len(board) == 5 and evaluate(board) == rank:
        return False
    hr = [RANKS.index(c[0]) + 2 for c in hole]
    bc = Counter(RANKS.index(c[0]) + 2 for c in board)
    if category == 2:
        return hr[0] != hr[1] and set(hr) == set(rank[1:3]) and all(bc[r] for r in hr)
    if category == 3:
        return hr[0] == hr[1] == rank[1] and bc[hr[0]] == 1
    if category in (4, 5, 8):
        return any(evaluate(five) == rank and any(c in hole for c in five)
                   for five in combinations(tuple(hole) + tuple(board), 5))
    if category == 6:
        return any(r in hr and bc[r] < needed for r, needed in ((rank[1], 3), (rank[2], 2)))
    if category == 7:
        return rank[1] in hr and bc[rank[1]] < 4
    return False
