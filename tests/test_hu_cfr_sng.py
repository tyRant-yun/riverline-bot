"""SNG adapter behavior; synthetic fixture is never a strength gate."""
from copy import deepcopy
from pathlib import Path
import pytest
from test_hu_cfr_reference import request, prepare_fixture
from hu_cfr_reference.package import load_package
from hu_cfr_sng.base_runtime import Runtime as BaseRuntime
from hu_cfr_sng.frozen import FrozenCore
from hu_cfr_sng.runtime import Runtime, Guard
from hu_cfr_sng.contracts import hu_raw

@pytest.fixture
def runtime(tmp_path):
    b = prepare_fixture(tmp_path)
    old, _, _ = load_package(b['path'], b['manifestSha256'], allow_synthetic=True)
    old.core.close()
    value = Runtime(BaseRuntime(old.blueprint, FrozenCore(Path(b['path']) / 'core')))
    yield value
    value.core.close()

@pytest.mark.parametrize('bb,starts,reason', [(100,[10000,10000],None),(200,[10000,10000],'unsupported-blinds'),(100,[6500,13500],'unsupported-depth'),(600,[2000,18000],'unsupported-blinds')])
def test_exact_blueprint_or_real_frozen_switch(runtime, bb, starts, reason):
    r = request();r.update(bigBlind=bb,smallBlind=bb//2,startingStacks=starts,bets=[bb,bb//2],pot=bb+bb//2,stacks=[starts[0]-bb,starts[1]-bb//2])
    r['legal']=[{'kind':'fold'},{'kind':'call','amount':bb//2},{'kind':'raise','min':bb*2,'max':starts[1]}]
    reply=runtime.decide(r)
    assert reply['source']=='hu-cfr-reference/0.3'
    assert reply['fallback']==reason
    assert reply['policy']['origin']==('frozen-core' if reason else 'cfr-preflop')
    if reason:
        assert reply['switchPoint']['reason']==reason
        assert runtime.core.instances[(r['sessionId'],r['playerId'],bb)].big_blind==bb
        assert runtime.probabilities(r)[3]=='frozen-core'


def test_short_blind_posts_are_capped():
    r=request();r.update(startingStacks=[80,19920],bigBlind=200,smallBlind=100)
    assert [e['amount'] for e in hu_raw(r).action_history[:2]] == [100,80]

@pytest.mark.parametrize('patch',[{'answer':{}},{'opponentCards':['Ks','Kh']},{'smallBlind':51},{'bigBlind':20001},{'originPlayers':6}])
def test_strict_information_boundary(runtime,patch):
    with pytest.raises(ValueError):runtime.decide({**request(),**patch})


def test_review_replays_hero_prefix_without_applying_hero_factor(runtime):
    r=request(); public={k:v for k,v in r.items() if k!='ownCards'}
    q=deepcopy(public);q.update(actor=0,sequence=1,bets=[100,250],stacks=[9900,9750],pot=350,history=[{'actor':1,'street':0,'kind':'raise','amount':250}],legal=[{'kind':'fold'},{'kind':'call','amount':150},{'kind':'raise','min':400,'max':10000}])
    observations=[{'request':public,'action':{'kind':'raise','amount':250}},{'request':q,'action':{'kind':'call'}}]
    result=runtime.bot_ranges(observations,[],apply_seats=[0])
    assert result['appliedPhysicalSeats']==[0]
    assert result['factorsBB_SB'][1]==[1.0]*1326
    assert result['factorsBB_SB'][0]==[.3]*1326
    assert sum(result['originDecisionCounts'].values())==1326
    with pytest.raises(ValueError,match='complete_public_prefix'):runtime.bot_ranges(observations[1:],[],apply_seats=[0])
    observations[0]['request']['ownCards']=['As','Ah']
    with pytest.raises(ValueError,match='real_private'):runtime.bot_ranges(observations,[],apply_seats=[0])


def test_guard_not_extended_to_new_blinds():
    from test_hu_cfr_guard import request as river_request
    r=river_request();r.update(smallBlind=50,bigBlind=100)
    assert Guard.eligible(r)
    r.update(smallBlind=100,bigBlind=200)
    assert not Guard.eligible(r)
