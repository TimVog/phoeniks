"""The local server answers its own page only.

A web page open in a browser on the same machine can send requests to 127.0.0.1. It cannot
read the answers, but the request still runs, and /api/save writes a file. These tests drive
the app directly over ASGI, as the browser would reach it.
"""

from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path

from phoeniks.gui import main

ROOT = Path(__file__).resolve().parents[2]
GUI = ROOT / "src" / "phoeniks" / "gui"


OWN = "127.0.0.1:8765"
BODY = json.dumps({"name": "trace.csv", "head": base64.b64encode(b"time,signal\n").decode()})


def status(method: str = "POST", path: str = "/api/head", host: str = OWN,
           origin: str | None = None, content_type: str | None = "application/json",
           body: str = BODY) -> int:
    """The status the app answers a request with."""
    headers = [(b"host", host.encode())]
    if origin is not None:
        headers.append((b"origin", origin.encode()))
    if content_type is not None:
        headers.append((b"content-type", content_type.encode()))
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
             "method": method, "scheme": "http", "path": path, "raw_path": path.encode(),
             "query_string": b"", "root_path": "", "headers": headers,
             "client": ("127.0.0.1", 50000), "server": ("127.0.0.1", 8765)}
    sent = {"done": False}
    answer = {}

    async def receive():
        if sent["done"]:
            return {"type": "http.disconnect"}
        sent["done"] = True
        return {"type": "http.request", "body": body.encode(), "more_body": False}

    async def send(message):
        if message["type"] == "http.response.start":
            answer["status"] = message["status"]

    asyncio.run(main.app(scope, receive, send))
    return answer["status"]


def test_the_own_page_is_answered():
    assert status(origin=f"http://{OWN}") == 200
    assert status() == 200   # no Origin, as a same-origin request may come
    assert status("GET", "/api/build", body="") == 200


def test_another_origin_is_refused():
    assert status(origin="https://example.org") == 403
    assert status("DELETE", "/api/jobs/abc", origin="https://example.org", content_type=None,
                  body="") == 403


def test_a_body_other_than_json_is_refused():
    """A cross-origin request with a JSON content type needs the server's permission first,
    which this server never gives. One sent as plain text needs none, and was read as JSON."""
    assert status(content_type="text/plain") == 415
    assert status(content_type=None) == 415


def test_another_host_name_is_refused():
    """A site whose own domain points at 127.0.0.1 reaches the server as the same origin."""
    assert status(host="attacker.example:8765", origin="http://attacker.example:8765") == 400
    assert status("GET", "/api/build", host="attacker.example:8765", body="") == 400


def test_quit_is_answered_as_the_page_sends_it(monkeypatch):
    """Through the server's own checks, the way the page asks: a POST with an empty JSON body.
    A direct call of the function passed while the page's request was refused."""
    import threading

    stop = threading.Event()
    monkeypatch.setattr(main, "_quit", [])
    main.allow_quit(stop.set)
    assert 'call("POST", "/api/quit", {})' in (GUI / "static" / "app.js").read_text("utf-8")
    assert status(path="/api/quit", content_type=None, body="") != 200, "only JSON ends it"
    assert not stop.is_set()
    assert status(path="/api/quit", origin=f"http://{OWN}", body="{}") == 200
    assert stop.is_set()
