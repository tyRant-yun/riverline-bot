"""Bounded six-player JSONL consumer. Package verification precedes strategy import."""

from pathlib import Path
import json
import sys

from integrity import strict_json, verify_package


def main():
    sys.dont_write_bytecode = True
    if len(sys.argv) != 2:
        raise ValueError("package_directory_required")
    package = Path(sys.argv[1]).resolve()
    source = verify_package(package)
    sys.path.insert(0, str(package))
    from sixmax_bot.runtime import Runtime

    runtime = Runtime()
    print(json.dumps({"ready": True, "contract": source["contract"], "source": source["id"]}), flush=True)
    while True:
        line = sys.stdin.buffer.readline(65538)
        if not line:
            return
        if len(line) > 65536 or not line.endswith(b"\n"):
            raise ValueError("request_frame_limit")
        request = None
        try:
            request = strict_json(line)
            response = {"ok": True, "reply": runtime.reply(request)}
        except Exception:
            request_id = request.get("requestId") if type(request) is dict else None
            if type(request_id) is not str or len(request_id) > 36:
                request_id = None
            response = {"ok": False, "requestId": request_id, "error": "invalid_request_or_decision"}
        frame = json.dumps(response, allow_nan=False, separators=(",", ":"))
        if len(frame.encode()) > 16384:
            raise ValueError("reply_frame_limit")
        print(frame, flush=True)


if __name__ == "__main__":
    main()
