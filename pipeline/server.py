#!/usr/bin/env python3
"""GitHub webhook receiver for the issue-to-PR demo.

One HTTP endpoint, one worker thread, one issue at a time. The receiver only
does three things: verify the signature, filter events, and hand the issue
number to the worker. Everything else lives in ``worker.py``.

Run:

    WEBHOOK_SECRET=... python pipeline/server.py --port 8787

Environment:
    WEBHOOK_SECRET   shared secret configured on the GitHub hook (required)
    PIPELINE_DRY_RUN "1" logs the dispatch instead of spawning the agent
    PIPELINE_STATE   directory for logs and queue state
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import queue
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE = Path(os.environ.get("PIPELINE_STATE", ROOT / "pipeline" / "state"))
REPO = os.environ.get("PIPELINE_REPO", "AIYoukai/patchguard-demo")
DRY_RUN = os.environ.get("PIPELINE_DRY_RUN") == "1"

PENDING: "queue.Queue[int]" = queue.Queue()
_LOCK = threading.Lock()


def log(message: str) -> None:
    line = f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {message}"
    print(line, flush=True)
    STATE.mkdir(parents=True, exist_ok=True)
    with _LOCK, open(STATE / "server.log", "a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def dispatch_issue(number: int) -> None:
    """Hand one issue to the agent. Runs on the worker thread."""
    from worker import run_issue  # local import keeps --help cheap

    started = time.time()
    log(f"start issue #{number}{' (dry run)' if DRY_RUN else ''}")
    result = run_issue(number, dry_run=DRY_RUN)
    log(f"done issue #{number} in {time.time() - started:.1f}s: {result}")


def worker_loop() -> None:
    while True:
        number = PENDING.get()
        try:
            dispatch_issue(number)
        except Exception as exc:  # noqa: BLE001 - the loop must survive any handler bug
            log(f"issue #{number} failed: {exc!r}")
        finally:
            PENDING.task_done()


class Handler(BaseHTTPRequestHandler):
    server_version = "patchguard-webhook/1.0"

    def do_POST(self) -> None:  # noqa: N802 - stdlib naming
        if self.path != "/webhook":
            self.send_error(404, "not found")
            return

        length = int(self.headers.get("Content-Length", "0") or 0)
        body = self.rfile.read(length)
        secret = self.server.webhook_secret  # type: ignore[attr-defined]
        signature = self.headers.get("X-Hub-Signature-256", "")
        expected = "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            log("rejected request with bad signature")
            self.send_error(401, "bad signature")
            return

        event = self.headers.get("X-GitHub-Event", "")
        try:
            payload = json.loads(body or b"{}")
        except json.JSONDecodeError:
            self.send_error(400, "invalid json")
            return

        action = payload.get("action")
        repository = (payload.get("repository") or {}).get("full_name")

        if event == "ping":
            self._accepted({"message": "pong"})
            return

        if (
            event == "issues"
            and action == "opened"
            and repository == self.server.repo  # type: ignore[attr-defined]
        ):
            number = payload["issue"]["number"]
            log(f"queued issue #{number} from {repository}")
            PENDING.put(number)
            self._accepted({"queued": number})
            return

        log(f"ignored event={event!r} action={action!r} repo={repository!r}")
        self._accepted({"ignored": True})

    def _accepted(self, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(202)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args) -> None:  # quieter access log
        log(f"http {self.address_string()} {fmt % args}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8787)
    args = parser.parse_args()

    secret = os.environ.get("WEBHOOK_SECRET")
    if not secret:
        raise SystemExit("WEBHOOK_SECRET is not set")

    STATE.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=worker_loop, name="issue-worker", daemon=True).start()

    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    httpd.webhook_secret = secret.encode()  # type: ignore[attr-defined]
    httpd.repo = REPO  # type: ignore[attr-defined]
    log(f"listening on http://{args.host}:{args.port}/webhook repo={REPO} dry_run={DRY_RUN}")
    httpd.serve_forever()


if __name__ == "__main__":
    main()
