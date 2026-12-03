"""SNG adapter behavior; synthetic fixture is never a strength gate."""
from copy import deepcopy
from pathlib import Path
import pytest
from test_hu_cfr_reference import request, prepare_fixture
from hu_cfr_reference.package import load_package
from hu_cfr_effective.base_runtime import Runtime as BaseRuntime
from hu_cfr_effective.frozen import FrozenCore
from hu_cfr_effective.runtime import Runtime, Guard
from hu_cfr_effective.contracts import hu_raw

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
    assert reply['source']=='hu-cfr-reference/0.4'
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


from hu_cfr_effective.observation import effective_observation


def excess_request(hero, *, excess=True, street=0, own=('As','Kh'), bb=100):
    r=request(1)
    short=2*bb
    starts=[198*bb,198*bb];starts[hero]=short
    if street==0:
        hero_bet=bb
        target=starts[1-hero] if excess else short
        history=([{'actor':1,'kind':'call','street':0}] if hero==1 else [])
        history+=[{'actor':1-hero,'kind':'raise','amount':target,'street':0}]
        board=[];prior=0
    else:
        prior=bb
        hero_bet=0
        target=starts[1-hero]-prior if excess else short-prior
        history=[{'actor':1,'kind':'call','street':0},{'actor':0,'kind':'check','street':0}, {'actor':1-hero,'kind':'raise','amount':target,'street':street}]
        board=['2h','7d','Tc']
    bets=[target,target];bets[hero]=hero_bet
    stacks=[starts[i]-prior-bets[i] for i in (0,1)]
    r.update(actor=hero,ownCards=list(own),smallBlind=bb//2,bigBlind=bb,startingStacks=starts,bets=bets,stacks=stacks,pot=sum(bets)+2*prior,street=street,board=board,history=history,sequence=len(history),legal=[{'kind':'fold'},{'kind':'call','amount':short-prior-hero_bet}])
    return r

@pytest.mark.parametrize('hero',[0,1])
@pytest.mark.parametrize('street',[0,1])
@pytest.mark.parametrize('bb',[100,600])
@pytest.mark.parametrize('own',[('As','Kh'),('Ah','Kh'),('7c','2d')])
def test_effective_projection_matches_equivalent_prices_and_actions(runtime,hero,street,bb,own):
    r=excess_request(hero,street=street,bb=bb,own=own)
    equivalent=excess_request(hero,excess=False,street=street,bb=bb,own=own)
    before=deepcopy(r)
    raw,meta=effective_observation(r)
    other,_=effective_observation(equivalent)
    snap=runtime.core.contracts.capture(raw,bb,r['startingStacks'])
    expected=runtime.core.contracts.capture(other,bb,r['startingStacks'])
    assert r==before
    assert meta['declaredHistory'][-1]['amount']==r['history'][-1]['amount']
    assert meta['uncalledExcess'][1-hero]>0
    assert snap.ledger.status==expected.ledger.status=='consistent'
    for field in ('pot','to_call','hero_bet','villain_bet','effective_stack_bb','preflop_prices','action_history'):
        assert getattr(snap,field)==getattr(expected,field),field
    assert snap.effective_stack_bb==(2 if street==0 else 1)
    assert snap.pot==(3*bb if street==0 else 3*bb)
    assert runtime.probabilities(r)==runtime.probabilities(equivalent)
    assert runtime.decide(r)['action']==runtime.decide(equivalent)['action']
    assert runtime.decide(r)['policy']['coreFallback'] is None

@pytest.mark.parametrize('hero',[0,1])
def test_raw_and_capped_call_authorities_both_project_identically(runtime,hero):
    r=excess_request(hero)
    raw=deepcopy(r);raw['legal'][1]['amount']=max(r['bets'])-r['bets'][hero]
    assert effective_observation(raw)[0].to_call==effective_observation(r)[0].to_call==100
    assert runtime.probabilities(raw)==runtime.probabilities(r)


def test_fractional_review_factors_and_full_prefix_remain_unchanged(runtime):
    # Same original mixture; no thresholding weights into binary support.
    r=request();pub={k:v for k,v in r.items() if k!='ownCards'}
    out=runtime.bot_ranges([{'request':pub,'action':{'kind':'call'}}],[],apply_seats=[1])
    assert out['factorsBB_SB'][1]==[.3]*1326
    assert out['snapshots'][0]['weightsBB_SB'][1]==[.3]*1326


@pytest.mark.parametrize('hero',[0,1])
def test_under_blind_remaining_call_uses_effective_price(runtime,hero):
    r=excess_request(hero); r['startingStacks'][hero]=150;r['stacks'][hero]=50;r['legal'][1]['amount']=50
    raw,meta=effective_observation(r)
    snap=runtime.core.contracts.capture(raw,100,r['startingStacks'])
    assert meta['contestablePot']==250 and snap.to_call==50
    assert snap.effective_stack_bb==1.5 and snap.ledger.status=='consistent'


def test_complete_public_prefix_review_consumes_effective_probabilities(runtime):
    current=excess_request(0)
    root=request(1);root.update(startingStacks=[200,19800],stacks=[100,19750],legal=[{'kind':'fold'},{'kind':'call','amount':50},{'kind':'raise','min':200,'max':19800}])
    observations=[{'request':{k:v for k,v in root.items() if k!='ownCards'},'action':{'kind':'raise','amount':19800}}, {'request':{k:v for k,v in current.items() if k!='ownCards'},'action':{'kind':'call'}}]
    out=runtime.bot_ranges(observations,[],apply_seats=[0])
    assert out['provider']=='hu-cfr-reference/0.4' and out['status']=='candidate'
    assert out['factorsBB_SB'][1]==[1.0]*1326
    for index in [0,50,500,1000,1325]:
        combo=runtime.blueprint.combo_order[index]
        r={**current,'ownCards':[combo[:2],combo[2:]]}
        dist=runtime.probabilities(r)[0]
        expected=sum(p for action,p in dist if action=={'kind':'call'})
        assert out['factorsBB_SB'][0][index]==expected
    observations[1]['execution']={'origin':'frozen-core','coreFallback':'timeout','fallback':'unsupported-depth'}
    assert runtime.bot_ranges(observations,[],apply_seats=[0])['status']=='unavailable'
