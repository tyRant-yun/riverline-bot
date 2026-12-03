"""Bounded 0.2 parent. Reuses transport, never mutates the base provider salt."""
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
from time import perf_counter

from hu_cfr_reference.blueprint import canonical, strict_json
from hu_cfr_reference.client import Client
from .contracts import validate
from hu_cfr_reference.contracts import validate_reply
from . import BASE_PROVIDER, PROVIDER
from .package import verify
from .runtime import Guard
from .price import check_protection


def check_reply(reply, request, ready):
    if type(reply) is not dict or reply.get('source') != PROVIDER or 'guard' not in reply:
        raise ValueError('guard-reply-identity')
    check_protection(reply.get('priceProtection'), reply, request)
    original = {k: v for k, v in reply.items() if k not in ('guard', 'priceProtection')}
    original['source'] = BASE_PROVIDER
    validate_reply(original, request, ready)
    guard = reply['guard']
    required = {'status', 'triggered', 'complete', 'canLose', 'opponentCombosChecked', 'minEquity', 'lowerBoundCentibb'}
    if (type(guard) is not dict or not required <= guard.keys() or not guard.keys() <= required | {'cached', 'cache'}
            or type(guard['status']) is not str or type(guard['triggered']) is not bool
            or type(guard['complete']) is not bool
            or guard['canLose'] is not None and type(guard['canLose']) is not bool
            or type(guard['opponentCombosChecked']) is not int or not 0 <= guard['opponentCombosChecked'] <= 990
            or guard['minEquity'] not in (None, 0, .5, 1)
            or guard['lowerBoundCentibb'] is not None and type(guard['lowerBoundCentibb']) is not int):
        raise ValueError('guard-proof-contract')
    if guard['triggered'] and (reply['action'] != {'kind': 'call'} or not guard['complete']
            or guard['canLose'] is not False or guard['opponentCombosChecked'] != 990
            or guard['status'] != 'proved' or guard['minEquity'] not in (.5, 1)
            or not Guard.eligible(request) or reply['policy']['origin'] == 'legal-safe'
            or reply['policy']['coreFallback'] or guard['lowerBoundCentibb'] is None or guard['lowerBoundCentibb'] < 1):
        raise ValueError('guard-incomplete-trigger')
    if guard['triggered']:
        call = next(a['amount'] for a in request['legal'] if a['kind'] == 'call')
        bound = (request['pot'] + call) // 2 - call if guard['minEquity'] == .5 else request['pot']
        if bound != guard['lowerBoundCentibb']:
            raise ValueError('guard-proof-price')
    return reply


class GuardClient(Client):
    def __init__(self, package, manifest_sha, *, command=None):
        self.package, self.manifest_sha = Path(package), manifest_sha
        self.command_override, self.child, self.ready = command, None, None
        self.start()

    def start(self):
        if self.child is not None:
            return
        started = perf_counter()
        manifest = verify(self.package, self.manifest_sha)
        command = self.command_override or [sys.executable, '-B', '-u', str(self.package / 'worker.py'),
                                            '--package', str(self.package), '--manifest-sha256', self.manifest_sha]
        self.frames = queue.Queue(maxsize=32)
        self.child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1'),
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        child, frames = self.child, self.frames

        def reader():
            try:
                while True:
                    line = child.stdout.readline(65537)
                    if not line or len(line) > 65536 or not line.endswith(b'\n'):
                        raise ValueError('guard-worker-frame-or-exit')
                    frame = strict_json(line)
                    if not isinstance(frame, dict):
                        raise ValueError('guard-worker-frame-object')
                    frames.put(frame, timeout=1)
            except Exception as error:
                try:
                    frames.put(error, timeout=1)
                except queue.Full:
                    pass

        threading.Thread(target=reader, daemon=True).start()
        try:
            self.ready = self.receive(2)
            if (self.ready.get('ready') is not True or self.ready.get('source') != PROVIDER
                    or self.ready.get('baseProvider') != BASE_PROVIDER or self.ready.get('testOnly') is not False
                    or self.ready.get('contract') != 'riverline-bot/2'
                    or any(self.ready.get(k) != manifest['blueprint'][v] for k, v in (
                        ('scenarioId', 'id'), ('treeHash', 'treeHash'), ('sourceSha256', 'sourceSha256'), ('blueprintSha256', 'sha256')))):
                raise ValueError('guard-worker-ready-identity')
            self.cold_ms = (perf_counter() - started) * 1000
        except BaseException:
            self.close()
            raise

    def decide(self, request):
        validate(request)
        self.start()
        started = perf_counter()
        try:
            self.child.stdin.write(canonical(request) + b'\n')
            self.child.stdin.flush()
            frame = self.receive(request['budgetMs'] / 1000)
            if frame.get('ok') is not True:
                raise ValueError('guard-worker-error')
            reply = check_reply(frame['reply'], request, self.ready)
            if (perf_counter() - started) * 1000 > request['budgetMs']:
                raise TimeoutError('guard-parent-deadline')
            return reply
        except Exception:
            # A poisoned process is never reused; pilot aborts rather than scoring a safe substitution.
            self.close()
            raise
