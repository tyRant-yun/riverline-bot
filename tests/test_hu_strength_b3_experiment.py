from lab.hu_strength_b3.experiment import first_divergence, plan_at
import pytest


def test_only_proved_guard_first_divergence():
    base = [{'actor': 1, 'street': 3, 'action': {'kind': 'fold'}}]
    new = [{'actor': 1, 'street': 3, 'action': {'kind': 'call'}, 'guard': {
        'triggered': True, 'complete': True, 'canLose': False,
        'opponentCombosChecked': 990, 'lowerBoundCentibb': 1}}]
    assert first_divergence(base, new)['decisionIndex'] == 0
    new[0]['guard']['complete'] = False
    with pytest.raises(ValueError, match='non_guard'):
        first_divergence(base, new)
    assert first_divergence(base, base) is None


def test_plan_identity(tmp_path):
    p = tmp_path / 'plan.json'
    p.write_text('{}')
    with pytest.raises(ValueError, match='hash_mismatch'):
        plan_at(p)
