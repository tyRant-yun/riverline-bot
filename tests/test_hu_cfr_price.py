"""SNG adapter behavior; synthetic fixture is never a strength gate."""
from copy import deepcopy
from pathlib import Path
import pytest
from test_hu_cfr_reference import request, prepare_fixture
from hu_cfr_reference.package import load_package
from hu_cfr_price.base_runtime import Runtime as BaseRuntime
from hu_cfr_price.frozen import FrozenCore
from hu_cfr_price.runtime import Runtime, Guard
from hu_cfr_price.contracts import hu_raw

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
    assert reply['source']=='hu-cfr-reference/0.5'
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


from hu_cfr_price.observation import effective_observation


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
    assert out['provider']=='hu-cfr-reference/0.5' and out['status']=='candidate'
    assert out['factorsBB_SB'][1]==[1.0]*1326
    for index in [0,50,500,1000,1325]:
        combo=runtime.blueprint.combo_order[index]
        r={**current,'ownCards':[combo[:2],combo[2:]]}
        dist=runtime.probabilities(r)[0]
        expected=sum(p for action,p in dist if action=={'kind':'call'})
        assert out['factorsBB_SB'][0][index]==expected
    observations[1]['execution']={'origin':'frozen-core','coreFallback':'timeout','fallback':'unsupported-depth'}
    assert runtime.bot_ranges(observations,[],apply_seats=[0])['status']=='unavailable'


from hu_cfr_price.price import model, quote, check_protection


def user_allin(hero=0, own=('As','Ah'), *, short=9768, long=10232, open_to=250, dealer=None):
    dealer=hero if dealer is None else dealer
    r=request(dealer)
    starts=[long,long];starts[hero]=short
    bets=[long,long];bets[hero]=open_to
    stacks=[0,0];stacks[hero]=short-open_to
    history=[] if hero==dealer else [{'actor':dealer,'street':0,'kind':'call'}]
    history += [{'actor':hero,'street':0,'kind':'raise','amount':open_to},{'actor':1-hero,'street':0,'kind':'raise','amount':long}]
    r.update(actor=hero,dealerSeat=dealer,ownCards=list(own),startingStacks=starts,stacks=stacks,bets=bets,pot=sum(bets),sequence=len(history),history=history,legal=[{'kind':'fold'},{'kind':'call','amount':short-open_to}])
    return r

@pytest.mark.parametrize('hero',[0,1])
@pytest.mark.parametrize('dealer',[0,1])
@pytest.mark.parametrize('own,action',[(('As','Ah'),'call'),(('Ks','Kh'),'call'),(('As','Kh'),'fold'),(('7s','2h'),'fold')])
def test_user_allin_price_rescue_generalizes_strong_pairs(runtime,hero,dealer,own,action):
    r=user_allin(hero,own,dealer=dealer)
    assert runtime.base.decide(r)['action']=={'kind':'fold'}
    reply=runtime.decide(r)
    assert reply['action']=={'kind':action}
    assert reply['priceProtection']['status']==('price-qualified' if action=='call' else 'price-not-qualified')
    assert reply['priceProtection']['applied']==(action=='call')
    assert reply['priceProtection']['contestablePot']==10018
    assert reply['priceProtection']['effectiveCall']==9518
    assert runtime.probabilities(r)[0]==[({'kind':action},1.0)]

@pytest.mark.parametrize('hero',[0,1])
@pytest.mark.parametrize('short,open_to',[(600,250),(1500,600),(9768,3000)])
def test_short_stack_and_other_committed_amounts_use_effective_price(runtime,hero,short,open_to):
    r=user_allin(hero,('As','Kh'),short=short,long=20000-short,open_to=open_to)
    q=quote(r)
    assert q['requiredEquity']==(short-open_to)/(2*short)
    expected='call' if q['applied'] else 'fold'
    assert runtime.decide(r)['action']=={'kind':expected}
    assert runtime.probabilities(r)[0]==[({'kind':expected},1.0)]

@pytest.mark.parametrize('hero',[0,1])
def test_integer_prices_on_both_sides_of_sampling_adjusted_boundary(runtime,hero):
    r=user_allin(hero,('As','Kh'))
    lower=quote(r)['equityLowerBound']
    boundary=9768*(1-2*lower)
    expensive=user_allin(hero,('As','Kh'),open_to=int(boundary)-2)
    cheaper=user_allin(hero,('As','Kh'),open_to=int(boundary)+2)
    assert quote(expensive)['requiredEquity']>lower>quote(cheaper)['requiredEquity']
    assert runtime.decide(expensive)['action']=={'kind':'fold'}
    assert runtime.decide(cheaper)['action']=={'kind':'call'}


def test_never_turns_original_call_into_fold(runtime):
    # BB facing a single short all-in open uses the original legacy call path.
    r=excess_request(0,own=('As','Kh'))
    before=runtime.base.decide(r)
    assert before['action']=={'kind':'call'}
    reply=runtime.decide(r)
    assert reply['action']==before['action'] and reply['priceProtection']['status']=='base-not-fold'


def test_price_model_scope_excludes_raiseable_nonallin_and_postflop(runtime):
    r=user_allin()
    r['legal'].append({'kind':'raise','min':9768,'max':9768})
    assert quote(r) is None
    assert runtime.decide(r)['action']==runtime.base.decide(r)['action']
    r=user_allin();r['history'][-1]['amount']=5000;r['bets'][1]=5000;r['stacks'][1]=5232;r['pot']=5250;r['legal'][1]['amount']=4750
    assert quote(r) is None
    assert runtime.decide(r)['action']==runtime.base.decide(r)['action']
    r=excess_request(0,street=1)
    assert quote(r) is None
    assert runtime.decide(r)['action']==runtime.base.decide(r)['action']


def test_model_artifact_full_class_domain_and_sampling_uncertainty():
    m=model()
    assert len(m['classRows'])==169 and m['samplesPerClass']==4096
    assert .03<m['conservativeMargin']<.04
    assert m['opponentClasses']==['AA','KK','QQ','AKs','AKo']


def test_allin_review_uses_price_protected_distribution_for_actual_bot(runtime):
    r=user_allin(0)
    # Every preceding public decision is included, with no real private cards.
    first=request(0);first.update(startingStacks=[9768,10232],stacks=[9718,10132],legal=[{'kind':'fold'},{'kind':'call','amount':50},{'kind':'raise','min':200,'max':9768}])
    second={**r,'actor':1,'sequence':1,'history':r['history'][:1],'stacks':[9518,10132],'bets':[250,100],'pot':350,'legal':[{'kind':'fold'},{'kind':'call','amount':150},{'kind':'raise','min':400,'max':10232}]}
    obs=[{'request':{k:v for k,v in q.items() if k!='ownCards'},'action':a} for q,a in [(first,{'kind':'raise','amount':250}),(second,{'kind':'raise','amount':10232}),(r,{'kind':'call'})]]
    out=runtime.bot_ranges(obs,[],apply_seats=[0])
    assert out['includesPreflopPriceProtection']
    aa=runtime.blueprint.combo_order.index('AsAh') if 'AsAh' in runtime.blueprint.combo_order else runtime.blueprint.combo_order.index('AhAs')
    assert out['snapshots'][-1]['weightsBB_SB'][1][aa]>0
    assert out['snapshots'][1]['applied'] is False
    # Same public final decision's protected probability is explicitly a call.
    assert runtime.probabilities(r)[0]==[({'kind':'call'},1.0)]



def test_preflop_snapshots_do_not_use_future_board_blockers(runtime):
    r=request();pub={k:v for k,v in r.items() if k!='ownCards'}
    observations=[{'request':pub,'action':{'kind':'call'}}]
    without=runtime.bot_ranges(observations,[],apply_seats=[1])
    future=runtime.bot_ranges(observations,['As','Kh','2d'],apply_seats=[1])
    assert future['snapshots']==without['snapshots']
    ci=next(i for i,c in enumerate(runtime.blueprint.combo_order) if 'As' in c)
    assert future['snapshots'][0]['weightsBB_SB'][1][ci]==.3
    assert future['factorsBB_SB'][0][ci]==future['factorsBB_SB'][1][ci]==0



def test_parent_rejects_forged_price_evidence(runtime):
    r=user_allin();reply=runtime.decide(r)
    check_protection(reply['priceProtection'],reply,r)
    forged=deepcopy(reply['priceProtection']);forged['requiredEquity']=.1
    with pytest.raises(ValueError,match='source-or-price'):check_protection(forged,reply,r)
    forged=deepcopy(reply);forged['action']={'kind':'fold'}
    with pytest.raises(ValueError,match='action'):check_protection(forged['priceProtection'],forged,r)
