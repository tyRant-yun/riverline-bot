"""Source-side parent boundary for acceptance/integration; no platform transport.

The product owns its final TypeScript provider. This client exercises the same
identity, source, legal-action, deadline and process-generation requirements.
"""

import math
from pathlib import Path
from queue import Empty, Full, Queue
import subprocess
import sys
from threading import Lock, Thread
from time import perf_counter

from .integrity import PROVIDER, strict_json, verify_package
from sixmax_bot.contracts import integer, validate_request
from sixmax_bot.runtime import safe_action


class Client:
    def __init__(self, package, command=None, startup_seconds=5):
        self.package = Path(package)
        self.command = command
        self.startup_seconds = startup_seconds
        self.child = None
        self.frames = None
        self.lock = Lock()

    @staticmethod
    def _read(stream, frames):
        # Each process owns its own queue. A late reader cannot resolve a later generation.
        try:
            while True:
                line = stream.readline(16386)
                if not line or len(line) > 16384 or not line.endswith(b"\n"):
                    raise ValueError("worker_stream_closed_or_oversized")
                frames.put_nowait(strict_json(line))
        except (Exception, Full):
            try:
                frames.put_nowait(ValueError("worker_stream_invalid"))
            except Full:
                pass

    def _receive(self, timeout):
        try:
            frame = self.frames.get(timeout=max(0, timeout))
        except Empty:
            raise ValueError("worker_deadline") from None
        if isinstance(frame, Exception):
            raise frame
        return frame

    @staticmethod
    def _write(stream, frame, completed):
        try:
            stream.write(frame)
            stream.flush()
            completed.put_nowait(True)
        except Exception:
            completed.put_nowait(False)

    def start(self):
        if self.child is not None:
            return
        verify_package(self.package)
        command = self.command or [sys.executable, "-B", "-u",
                                   str(Path(__file__).with_name("worker.py")), str(self.package)]
        self.frames = Queue(maxsize=8)
        self.child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=subprocess.DEVNULL,
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        Thread(target=self._read, args=(self.child.stdout, self.frames), daemon=True).start()
        try:
            frame = self._receive(self.startup_seconds)
            if frame != {"ready": True, "contract": "riverline-bot/2", "source": PROVIDER}:
                raise ValueError("worker_handshake")
        except Exception:
            self.close()
            raise

    def _verify_reply(self, frame, obs):
        if type(frame) is not dict or frame.keys() != {"ok", "reply"} or frame["ok"] is not True:
            raise ValueError("worker_error_frame")
        reply = frame["reply"]
        if type(reply) is not dict or reply.keys() != {
                "requestId", "handId", "revision", "sequence", "source", "action", "elapsedMs", "fallback"}:
            raise ValueError("worker_reply_fields")
        if (reply["requestId"] != obs.request_id or reply["handId"] != obs.hand_id
                or type(reply["revision"]) is not int or reply["revision"] != obs.revision
                or type(reply["sequence"]) is not int or reply["sequence"] != obs.sequence
                or reply["source"] != PROVIDER):
            raise ValueError("worker_reply_identity")
        if (type(reply["elapsedMs"]) not in (int, float) or not math.isfinite(reply["elapsedMs"])
                or reply["elapsedMs"] < 0 or (reply["fallback"] is not None
                and (type(reply["fallback"]) is not str or len(reply["fallback"]) > 120))):
            raise ValueError("worker_reply_metadata")
        action = reply["action"]
        if type(action) is not dict or type(action.get("kind")) is not str:
            raise ValueError("worker_action")
        legal = obs.menu(action["kind"])
        if not legal or action.keys() != ({"kind", "amount"} if legal.kind == "raise" else {"kind"}):
            raise ValueError("worker_action")
        if legal.kind == "raise" and not integer(action["amount"], legal.min, legal.max):
            raise ValueError("worker_raise_amount")
        return reply

    def decide(self, raw):
        obs = validate_request(raw)
        started = perf_counter()
        if not self.lock.acquire(blocking=False):
            return {"action": safe_action(obs), "executed": "legal-safe/1",
                    "fallback": "worker_busy", "elapsedMs": 0}
        try:
            self.start()
            # Prewarming is separate, as in the product. The decision window starts here.
            deadline = perf_counter() + (obs.budget_ms + 100) / 1000
            import json
            frame = json.dumps(raw, allow_nan=False, separators=(",", ":")).encode() + b"\n"
            if len(frame) > 65536:
                raise ValueError("request_frame_limit")
            completed = Queue(maxsize=1)
            Thread(target=self._write, args=(self.child.stdin, frame, completed), daemon=True).start()
            try:
                if not completed.get(timeout=max(0, deadline - perf_counter())):
                    raise ValueError("worker_input_closed")
            except Empty:
                raise ValueError("worker_input_deadline") from None
            reply = self._verify_reply(self._receive(deadline - perf_counter()), obs)
            if perf_counter() > deadline:
                raise ValueError("worker_deadline")
            return {"action": reply["action"], "executed": PROVIDER,
                    "fallback": reply["fallback"], "elapsedMs": (perf_counter() - started) * 1000}
        except Exception:
            self.close()
            return {"action": safe_action(obs), "executed": "legal-safe/1",
                    "fallback": "worker_failed_or_deadline", "elapsedMs": (perf_counter() - started) * 1000}
        finally:
            self.lock.release()

    def close(self):
        child, self.child = self.child, None
        self.frames = None
        if child is not None:
            try:
                child.terminate()
                child.wait(timeout=0.1)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    child.kill()
                    child.wait(timeout=0.1)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            for stream in (child.stdin, child.stdout):
                if stream is not None:
                    stream.close()
