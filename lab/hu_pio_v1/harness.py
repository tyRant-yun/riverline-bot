"""Process isolation and physical-seat mapping around existing product boundaries."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import uuid

PROVIDER = 'hu-v2.2.2-experimental'
DECK = tuple(r + s for r in '23456789TJQKA' for s in 'cdhs')
REQUEST_FIELDS = frozenset('''contract requestId handId sessionId revision sequence playerId
originPlayers actor dealerSeat street ownCards board stacks startingStacks bets active pot
smallBlind bigBlind handIndex history legal seed budgetMs'''.split())


def fingerprint(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class ProtocolError(RuntimeError):
    pass


class JsonProcess:
    """Single-flight bounded JSONL transport. A timeout poisons this process forever."""
    def __init__(self, command, cwd, *, ready=False, timeout=10):
        self.timeout = timeout
        self.sequence = 0
        self.closed = False
        self.frames = queue.Queue(maxsize=32)
        environment = dict(os.environ, PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1')
        self.child = subprocess.Popen(
            command, cwd=cwd, env=environment, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        threading.Thread(target=self._read, daemon=True).start()
        try:
            self.greeting = self._receive() if ready else None
            if ready and self.greeting.get('ready') is not True:
                raise ProtocolError('missing_ready')
        except BaseException:
            self.close()
            raise

    def _read(self):
        try:
            while True:
                line = self.child.stdout.readline(131073)
                if not line:
                    self.frames.put(ProtocolError('process_closed'), timeout=1)
                    return
                if len(line) > 131072 or not line.endswith(b'\n'):
                    raise ProtocolError('response_frame_limit')
                frame = json.loads(line)
                if not isinstance(frame, dict):
                    raise ProtocolError('response_not_object')
                self.frames.put(frame, timeout=1)
        except Exception as error:
            try:
                self.frames.put(ProtocolError(str(error)), timeout=1)
            except queue.Full:
                pass

    def _receive(self):
        try:
            frame = self.frames.get(timeout=self.timeout)
        except queue.Empty as error:
            raise ProtocolError('process_deadline') from error
        if isinstance(frame, Exception):
            raise frame
        return frame

    def call(self, payload):
        if self.closed:
            raise ProtocolError('process_already_closed')
        self.sequence += 1
        request = {'id': self.sequence, **deepcopy(payload)}
        try:
            self.child.stdin.write((json.dumps(request, allow_nan=False) + '\n').encode())
            self.child.stdin.flush()
            result = self._receive()
            if result.get('id') != self.sequence or type(result.get('ok')) is not bool:
                raise ProtocolError('response_identity')
            if not result['ok']:
                raise ProtocolError('remote_error: ' + str(result.get('error')))
            if not isinstance(result.get('result'), dict):
                raise ProtocolError('missing_result')
            return result['result']
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.child.poll() is None:
            try:
                self.child.stdin.close()  # bridge EOF closes its product worker in finally
                self.child.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                if os.name == 'nt':
                    subprocess.run(['taskkill', '/PID', str(self.child.pid), '/T', '/F'],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=subprocess.CREATE_NO_WINDOW, check=False)
                else:
                    self.child.kill()
                self.child.wait(timeout=5)
        self.child.stdout.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class Rules:
    def __init__(self, product):
        product = Path(product)
        self.process = JsonProcess(
            [str(product / '.venv-rules/Scripts/python.exe'), '-B', '-u',
             str(product / 'engines/rules/helper.py')], product)

    def replay(self, deck, actions=(), *, starts=(10000, 10000), dealer=1, trace=None):
        if dealer not in (0, 1):
            raise ValueError('HU physical dealer must be 0 or 1')
        swap = 1 - dealer  # PokerKit helper has local SB/button at seat 1.
        local_deck = list(deck[2:4]) + list(deck[:2]) + list(deck[4:]) if swap else list(deck)
        local_actions = [{**a, 'actor': a['actor'] ^ swap} for a in deepcopy(actions)]
        value = {'players': 2, 'deck': local_deck, 'stacks': list(starts)[::(-1 if swap else 1)],
                 'actions': local_actions}
        if trace is not None:
            value['trace'] = deepcopy(trace)
        result = self.process.call({'input': value})
        if result.get('version') != '0.7.8':
            raise ProtocolError('PokerKit_version_mismatch')
        if swap:
            self._swap(result)
            for event in result['events']:
                event['actor'] ^= 1
            for frame in result.get('trace', {}).get('frames', []):
                self._swap(frame['snapshot'])
                if frame['actor'] is not None:
                    frame['actor'] ^= 1
                if frame.get('returned') is not None:
                    frame['returned'].reverse()
        if sum(result['stacks']) + result['pot'] != sum(starts):
            raise ProtocolError('chip_conservation')
        if result['complete'] and (sum(result['payoffs']) != 0 or result['pot'] != 0):
            raise ProtocolError('terminal_settlement')
        return result

    @staticmethod
    def _swap(result):
        for key in ('stacks', 'bets', 'active', 'payoffs', 'holes', 'shown'):
            if key in result:
                result[key].reverse()
        if result.get('actor') is not None:
            result['actor'] ^= 1

    def close(self):
        self.process.close()


def observation(view, *, dealer=1, starts=(10000, 10000), hand_key='hand', hand_index=1,
                session_key='session', seed='baseline-policy', budget=500):
    """A fresh object built by whitelist; full rules view never reaches the Bot."""
    if view['complete'] or view['actor'] is None:
        raise ValueError('Cannot ask a Bot after hand completion')
    actor = view['actor']
    identity = lambda value: str(uuid.uuid5(uuid.NAMESPACE_URL, value))
    request = {
        'contract': 'riverline-bot/2',
        'requestId': identity(f'{hand_key}/decision/{len(view["events"])}'),
        'handId': identity(hand_key), 'sessionId': identity(session_key),
        'revision': 0, 'sequence': len(view['events']), 'playerId': f'physical-{actor}',
        'originPlayers': 2, 'actor': actor, 'dealerSeat': dealer, 'street': view['street'],
        'ownCards': list(view['holes'][actor]), 'board': list(view['board']),
        'stacks': list(view['stacks']), 'startingStacks': list(starts),
        'bets': list(view['bets']), 'active': list(view['active']), 'pot': view['pot'],
        'smallBlind': 50, 'bigBlind': 100, 'handIndex': hand_index,
        'history': deepcopy(view['events']), 'legal': deepcopy(view['legal']),
        'seed': seed, 'budgetMs': budget,
    }
    if set(request) != REQUEST_FIELDS:
        raise ProtocolError('observation_whitelist')
    return request


class ProductBot:
    def __init__(self, product):
        bridge = Path(__file__).with_name('bot_bridge.mjs')
        self.process = JsonProcess(['node', '--import', 'tsx', str(bridge), str(product)],
                                   product, ready=True, timeout=10)
        if self.process.greeting.get('provider') != PROVIDER:
            self.process.close()
            raise ProtocolError('provider_mismatch')

    def decide(self, request):
        result = self.process.call({'request': request})
        if result.get('executed') not in (PROVIDER, 'legal-safe/1'):
            raise ProtocolError('unexpected_provider')
        validate_action(result['action'], request['legal'])
        return result

    def close(self):
        self.process.close()


def validate_action(action, legal):
    if not isinstance(action, dict) or action.get('kind') not in {a['kind'] for a in legal}:
        raise ProtocolError('illegal_action')
    if action['kind'] == 'raise':
        menu = next(a for a in legal if a['kind'] == 'raise')
        if (set(action) != {'kind', 'amount'} or type(action['amount']) is not int
                or not menu['min'] <= action['amount'] <= menu['max']):
            raise ProtocolError('illegal_raise_to')
    elif set(action) != {'kind'}:
        raise ProtocolError('unexpected_action_fields')


def play_hand(rules, bot, deck, *, dealer=1, hand_key='hand', hand_index=1,
              starts=(10000, 10000), passive_seat=None):
    """Drive a real whole hand. Both policies see only their own observation."""
    actions, decisions = [], []
    for _ in range(200):
        view = rules.replay(deck, actions, starts=starts, dealer=dealer)
        if view['complete']:
            return {'dealer': dealer, 'actions': actions, 'payoffs': view['payoffs'],
                    'stacks': view['stacks'], 'board': view['board'], 'decisions': decisions}
        request = observation(view, dealer=dealer, starts=starts, hand_key=hand_key,
                              hand_index=hand_index, session_key=hand_key)
        if view['actor'] == passive_seat:
            kind = 'check' if any(a['kind'] == 'check' for a in view['legal']) else 'call'
            reply = {'action': {'kind': kind}, 'executed': 'synthetic-passive/1'}
        else:
            reply = bot.decide(request)
        validate_action(reply['action'], view['legal'])
        # Match the product service: do not invent call amounts absent from BotReply.
        actions.append({'actor': view['actor'], **reply['action']})
        decisions.append({'actor': view['actor'], 'street': view['street'],
                          'ownCards': request['ownCards'], 'reply': reply})
    raise ProtocolError('hand_action_limit')
