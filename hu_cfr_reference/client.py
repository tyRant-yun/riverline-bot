"""Bounded independent parent for the new provider, not a product registration."""
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
from time import perf_counter

from . import PROVIDER
from .blueprint import sha, strict_json
from .contracts import safe_action, validate, validate_reply


class Client:
    def __init__(self, package, manifest_sha, *, synthetic=False, command=None):
        self.package, self.manifest_sha, self.synthetic = Path(package), manifest_sha, synthetic
        self.command_override = command
        self.child = None
        self.ready = None
        self.start()

    def start(self):
        if self.child is not None:
            return
        started = perf_counter()
        data = (self.package / 'manifest.json').read_bytes()
        if sha(data) != self.manifest_sha:
            raise ValueError('parent-package-manifest-hash')
        manifest = strict_json(data)
        command = self.command_override or [sys.executable, '-B', '-u', str(self.package / 'worker.py'),
                                           '--package', str(self.package), '--manifest-sha256', self.manifest_sha]
        if self.synthetic and self.command_override is None:
            command.append('--test-synthetic')
        self.frames = queue.Queue(maxsize=32)
        self.child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL,
                                      env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1'),
                                      creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        child, frames = self.child, self.frames

        def read():
            try:
                while True:
                    line = child.stdout.readline(65537)
                    if not line:
                        raise ValueError('worker-closed')
                    if len(line) > 65536 or not line.endswith(b'\n'):
                        raise ValueError('worker-frame-limit')
                    frame = strict_json(line)
                    if not isinstance(frame, dict):
                        raise ValueError('worker-frame-not-object')
                    frames.put(frame, timeout=1)
            except Exception as error:
                try:
                    frames.put(error, timeout=1)
                except queue.Full:
                    pass

        threading.Thread(target=read, daemon=True).start()
        try:
            self.ready = self.receive(2.0)
            reference = manifest['blueprint']
            if (self.ready.get('ready') is not True or self.ready.get('source') != PROVIDER
                    or self.ready.get('contract') != 'riverline-bot/2'
                    or self.ready.get('testOnly') is not manifest['testOnly']
                    or any(self.ready.get(k) != reference[v] for k, v in
                           (('scenarioId', 'id'), ('treeHash', 'treeHash'),
                            ('blueprintSha256', 'sha256'), ('sourceSha256', 'sourceSha256')))):
                raise ValueError('worker-ready-identity')
            if self.ready.get('testOnly') and not self.synthetic:
                raise ValueError('synthetic_worker_not_allowed')
            self.cold_ms = (perf_counter() - started) * 1000
        except BaseException:
            self.close()
            raise

    def receive(self, timeout):
        try:
            frame = self.frames.get(timeout=timeout)
        except queue.Empty as error:
            raise TimeoutError('parent-deadline') from error
        if isinstance(frame, Exception):
            raise frame
        return frame

    def decide(self, request):
        validate(request)
        self.start()
        started = perf_counter()
        try:
            from .blueprint import canonical
            self.child.stdin.write(canonical(request) + b'\n')
            self.child.stdin.flush()
            frame = self.receive(request['budgetMs'] / 1000.0)
            if not frame.get('ok') or not isinstance(frame.get('reply'), dict):
                raise ValueError('worker-error')
            reply = frame['reply']
            validate_reply(reply, request, self.ready)
            if (perf_counter() - started) * 1000 > request['budgetMs']:
                raise TimeoutError('parent-deadline')
            return reply
        except Exception as error:
            self.close()
            return {'requestId': request['requestId'], 'handId': request['handId'],
                    'revision': request['revision'], 'sequence': request['sequence'],
                    'source': PROVIDER, 'action': safe_action(request),
                    'elapsedMs': (perf_counter() - started) * 1000,
                    'fallback': str(error)[:120], 'policy': {'origin': 'legal-safe', 'coreFallback': str(error)[:120],
                    'blueprintId': self.ready['scenarioId'], 'blueprintSha256': self.ready['blueprintSha256'],
                    'treeHash': self.ready['treeHash'], 'sourceSha256': self.ready['sourceSha256'], 'nodeOffset': None},
                    'switchPoint': {'sequence': request['sequence'], 'street': request['street'], 'reason': str(error)[:120]}}

    def close(self):
        child, self.child = self.child, None
        if child is not None:
            if child.poll() is None:
                if os.name == 'nt':
                    subprocess.run(['taskkill', '/PID', str(child.pid), '/T', '/F'],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=subprocess.CREATE_NO_WINDOW, check=False, timeout=3)
                else:
                    child.kill()
            child.wait(timeout=3)
            child.stdin.close()
            child.stdout.close()
