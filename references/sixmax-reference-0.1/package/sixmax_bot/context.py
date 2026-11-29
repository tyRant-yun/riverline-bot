"""Replay only public chip flow. Legal action/reopening remains the rule engine's job."""

from dataclasses import dataclass

from .contracts import Event, SixmaxObservation, require

POSITIONS = ("SB", "BB", "UTG", "HJ", "CO", "BTN")


@dataclass(frozen=True)
class SixmaxContext:
    observation: SixmaxObservation
    actor: int
    position: str
    history: tuple[Event, ...]
    stacks: tuple[int, ...]
    bets: tuple[int, ...]
    active: tuple[bool, ...]
    contributions: tuple[int, ...]
    effective_chips: tuple[int, ...]
    family: str
    raises: tuple[Event, ...]
    full_raises: int
    short_raise: bool
    limped: bool
    callers: int


def capture(obs):
    require(isinstance(obs, SixmaxObservation), "unvalidated_observation")
    def canonical(seat):
        return (seat - obs.dealer_seat + 11) % 6

    def physical(seat):
        return (obs.dealer_seat - 5 + seat) % 6
    actor = canonical(obs.actor)
    history = tuple(Event(canonical(e.actor), e.kind, e.street, e.amount) for e in obs.history)
    stacks = [10000] * 6
    bets = [50, 100, 0, 0, 0, 0]
    stacks[0] -= 50
    stacks[1] -= 100
    active = [True] * 6
    street = 0
    pending = set(range(6))
    expected = 2
    high = 100
    last_full = 100
    raises = []
    full_raises = 0
    short_raise = False
    limped = False
    callers = 0

    def next_actor(after):
        return next(((after + n) % 6 for n in range(1, 7)
                     if (after + n) % 6 in pending), None)

    def advance():
        nonlocal street, bets, high, last_full, pending, expected
        require(not pending, "history_unfinished_street")
        # PokerKit returns unmatched chips during collection, before the next street.
        ordered = sorted(bets, reverse=True)
        if ordered[0] > ordered[1]:
            owner = bets.index(ordered[0])
            stacks[owner] += ordered[0] - ordered[1]
        bets = [0] * 6
        street += 1
        high = 0
        last_full = 100
        pending = {i for i in range(6) if active[i] and stacks[i] > 0}
        expected = next_actor(5)

    for event in history:
        require(event.street >= street, "history_street_order")
        while street < event.street:
            advance()
        seat = event.actor
        require(seat == expected and seat in pending and active[seat] and stacks[seat] > 0,
                "history_actor_order")
        call = min(high - bets[seat], stacks[seat])
        if event.kind == "raise":
            target = event.amount
            require(high < target <= bets[seat] + stacks[seat], "history_raise_to")
            increment = target - high
            full = increment >= last_full
            require(full or target == bets[seat] + stacks[seat], "history_nonallin_short_raise")
            stacks[seat] -= target - bets[seat]
            bets[seat] = target
            high = target
            if full:
                last_full = increment
                pending = {i for i in range(6) if i != seat and active[i] and stacks[i] > 0}
            else:
                pending.discard(seat)
                pending |= {i for i in range(6) if i != seat and active[i]
                            and stacks[i] > 0 and bets[i] < high}
            if street == 0:
                raises.append(event)
                full_raises += full
                short_raise |= not full
                callers = 0
        else:
            pending.discard(seat)
            if event.kind == "fold":
                require(event.amount in (None, 0), "history_fold_amount")
                active[seat] = False
            elif event.kind == "check":
                require(call == 0 and event.amount in (None, 0), "history_check_price")
            else:
                require(call > 0 and event.amount in (None, call), "history_call_price")
                stacks[seat] -= call
                bets[seat] += call
                if street == 0:
                    limped |= not raises
                    callers += bool(raises)
        pending = {i for i in pending if active[i] and stacks[i] > 0}
        if sum(active) <= 1:
            pending.clear()
        expected = next_actor(seat)
    while street < obs.street:
        advance()
    require(actor == expected, "current_actor_conflict")
    for i in range(6):
        p = physical(i)
        require(stacks[i] == obs.stacks[p] and bets[i] == obs.bets[p]
                and active[i] == obs.active[p], "history_ledger_conflict")
    require(sum(10000 - s for s in stacks) == obs.pot, "history_pot_conflict")
    if obs.street:
        family = "POSTFLOP"
    elif not raises and actor == 1:
        family = "BB_OPTION"
    elif limped:
        family = "LIMPED"
    elif not raises:
        family = "BB_OPTION" if actor == 1 else "RFI"
    elif short_raise or len(raises) > 1:
        family = "VS_RERAISE"
    else:
        family = "MULTIWAY" if callers else "VS_OPEN"
    effective = tuple(min(stacks[actor] + bets[actor], stacks[i] + bets[i])
                      if i != actor and active[i] else 0 for i in range(6))
    return SixmaxContext(obs, actor, POSITIONS[actor], history, tuple(stacks), tuple(bets),
                         tuple(active), tuple(10000 - s for s in stacks), effective, family,
                         tuple(raises), full_raises, short_raise, limped, callers)
