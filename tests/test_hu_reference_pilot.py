"""Pilot mechanics on explicit non-evaluation examples; no tuning on held-out deals."""
import sys

import pytest

from hu_cfr_reference.contracts import legal_action
from lab.hu_reference.pilot import (BASELINE, ROOT, SEEDS, STYLE, Peer, prepare_baseline,
                                    statistics_for)
from lab.hu_pio_v1.harness import DECK, Rules, observation


def test_paired_deal_statistic_uses_deals_not_individual_actions():
    result = statistics_for([1.0, -1.0, 3.0, -3.0])
    assert result['pairedDeals'] == 4 and result['deltaBBper100'] == 0
    low, high = result['normal95CI_BBper100']
    assert low < 0 < high and low == -high
    assert len(SEEDS) == 5 and len(set(SEEDS)) == 5
    with pytest.raises(ValueError):
        statistics_for([1.0])


def test_original_worker_and_independent_style_receive_only_real_public_observations(tmp_path):
    rules = Rules('E:/poker_coach')
    baseline = Peer(prepare_baseline(tmp_path / 'baseline'), BASELINE)
    style = Peer([sys.executable, '-B', '-u', '-m', 'lab.hu_reference.style_worker'], STYLE)
    try:
        actions = []
        for _ in range(40):
            state = rules.replay(list(DECK), actions)
            if state['complete']:
                assert sum(state['payoffs']) == 0
                break
            request = observation(state, hand_key='explicit-pilot-unit-only',
                                  seed='not-a-pilot-seed', budget=100)
            peer = baseline if state['actor'] == 1 else style
            reply = peer.decide(request)
            assert reply['source'] in (BASELINE, STYLE) and not reply.get('fallback')
            legal_action(reply['action'], request)
            actions.append({'actor': state['actor'], **reply['action']})
        else:
            raise AssertionError('whole-hand did not finish')
    finally:
        rules.close()
        baseline.close()
        style.close()


def test_style_has_no_blueprint_or_frozen_policy_dependency():
    source = (ROOT / 'lab/hu_reference/style_worker.py').read_text(encoding='utf-8')
    for forbidden in ('load_blueprint(', 'load_package(', 'v2_policy', 'preflop_score', '.cfr'):
        assert forbidden not in source
