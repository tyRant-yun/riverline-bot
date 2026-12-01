"""B02a regression cases: actual frozen routing and exact-menu identity, not EV."""
from copy import deepcopy

import pytest

from lab.hu_pio_v1.baseline import SOURCE, read, verify_identity
from lab.hu_pio_v1.harness import DECK, ProductBot, ProtocolError, Rules, observation
from lab.hu_pio_v1 import prices
from lab.hu_pio_v1.prices import (COMBOS, PROBES, audit_case, compare_menus,
                                  enumerate_request, reference_menus, reject_invalid,
                                  scenarios)

SPEC = SOURCE / 'lab/hu_pio_v1/specs/prices.json'


@pytest.fixture(scope='module')
def environment():
    baseline = read(SPEC.parent / 'baseline.json')
    product, package, source, review, _ = verify_identity(baseline)
    rules = Rules(product)
    try:
        with review.policy_modules(package, source) as modules:
            yield product, review, modules, rules, baseline
    finally:
        rules.close()


@pytest.mark.parametrize('case_id,route,off_grid', [
    ('first-in', '_simple_btn_first_in', False),
    ('limp-option', '_legacy_preflop', False),
    ('open-250', '_simple_bb_vs_open', False),
    ('open-260', '_simple_bb_vs_open', False),
    ('open-261', '_legacy_preflop', True),
    ('open-300', '_legacy_preflop', True),
    ('3bet-599', '_safe_btn_vs_3bet_boundary', True),
    ('3bet-600', '_simple_btn_vs_3bet', True),
    ('3bet-750', '_simple_btn_vs_3bet', True),
    ('3bet-1100', '_simple_btn_vs_3bet', True),
    ('3bet-1101', '_safe_btn_vs_3bet_boundary', True),
    ('4bet-1648', '_legacy_preflop', True),
    ('4bet-1649', '_simple_bb_vs_4bet', False),
    ('4bet-1651', '_simple_bb_vs_4bet', False),
    ('4bet-1652', '_legacy_preflop', True),
    ('limp-iso-400', '_simple_vs_limp_raise', False),
])
def test_frozen_routes_are_not_inferred_from_the_off_grid_flag(
        environment, case_id, route, off_grid):
    _, review, modules, rules, _ = environment
    case = next(c for c in scenarios(read(SPEC)) if c['id'] == case_id)
    view = rules.replay(list(DECK), case['actions'])
    row = enumerate_request(observation(view), modules, review, combos=[('As', 'Ah')])
    assert row['context'] == case['context']
    assert row['routeCalls'] == [route]
    assert row['offGrid'] is off_grid
    assert row['legalizationFallbackCount'] == 0


def test_open_three_bb_enumerates_all_combos_and_keeps_actual_raise_sizes(environment):
    _, review, modules, rules, _ = environment
    view = rules.replay(list(DECK), [{'actor': 1, 'kind': 'raise', 'amount': 300}])
    result = enumerate_request(observation(view), modules, review)
    assert len(COMBOS) == result['comboCount'] == 1326
    assert result['actions'] == {'call': 694, 'fold': 380, 'raise:600': 196, 'raise:700': 56}
    assert 'raise:900' not in result['actions']


def test_under_minimum_open_is_a_rule_rejection_in_both_physical_positions(environment):
    product, _, _, _, _ = environment
    case = next(c for c in scenarios(read(SPEC)) if c['id'] == 'open-199')
    for dealer in (0, 1):
        assert reject_invalid(case, dealer, product)['status'] == 'rule-rejected-as-expected'


@pytest.mark.parametrize('error', [
    'remote_error: Action does not match current actor',
    'remote_error: PokerKit version mismatch',
    'process_deadline',
])
def test_other_rule_failures_cannot_pass_the_under_minimum_price_gate(monkeypatch, error):
    class BrokenAuthority:
        calls = 0

        def __init__(self, _product):
            pass

        def replay(self, *_args, **_kwargs):
            self.calls += 1
            if self.calls > 1:
                raise ProtocolError(error)

        def close(self):
            pass

    monkeypatch.setattr(prices, 'Rules', BrokenAuthority)
    case = next(c for c in scenarios(read(SPEC)) if c['id'] == 'open-199')
    with pytest.raises(ProtocolError):
        reject_invalid(case, 1, 'unused-synthetic-authority')


def test_reference_menus_keep_same_open_different_trees_separate(environment):
    product, _, _, _, baseline = environment
    menus = reference_menus(product, baseline)
    rows = next(v for k, v in menus.items() if k == ((1, 'raise', 250, 0),))
    assert len(rows) == 3
    raise_sizes = {r['file']: next(a['amount'] for a in r['actions'] if a['kind'] == 'raise')
                   for r in rows}
    assert raise_sizes['100bb_25x_Limp.cfr'] == 750
    assert raise_sizes['100bb_25x_ONLY_HU.cfr'] == 750
    assert raise_sizes['HU_25x_100_SingleOpen.cfr'] == 1050
    counts = {'raise:1000': 10, 'call': 20, 'fold': 30}
    for result in compare_menus(counts, rows):
        assert result['provisionalExactMenuMatchCombos'] == 50
        assert result['sameKindDifferentSizeCombos'] == 10
        assert result['missingActionKindCombos'] == 0
        assert result['menuSemanticsQualified'] is False and result['actionEV'] is None


def test_actual_worker_matches_offline_at_price_edges_for_both_buttons(environment):
    product, review, modules, rules, baseline = environment
    menus = reference_menus(product, baseline)
    bot = ProductBot(product)
    try:
        for case_id in ('open-261', 'open-300', '3bet-600', '3bet-1101', 'limp-option'):
            case = next(c for c in scenarios(read(SPEC)) if c['id'] == case_id)
            a = audit_case(case, 0, rules, modules, review, bot, menus, combos=PROBES)
            b = audit_case(case, 1, rules, modules, review, bot, menus, combos=PROBES)
            assert a['actions'] == b['actions'] and a['routeCalls'] == b['routeCalls']
            assert a['referenceMenus'] == b['referenceMenus']
            assert len(a['workerChecks']) == len(b['workerChecks']) == 6
            assert a['historyReachAssessed'] is False
    finally:
        bot.close()


def test_frozen_matrix_cannot_silently_drop_boundary_cases():
    spec = read(SPEC)
    assert len(scenarios(spec)) == 51
    altered = deepcopy(spec)
    altered['threeBetTo'].remove(599)
    with pytest.raises(ValueError, match='frozen_price_matrix_changed'):
        scenarios(altered)
    altered = deepcopy(spec)
    altered['openTo'][0] = True
    with pytest.raises(ValueError, match='frozen_price_matrix_changed'):
        scenarios(altered)
