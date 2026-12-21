"""Sends one request straight to the API app inside the browser, with no web server, and returns
the status, headers, and body. Also has a helper that makes FastAPI run route functions directly
instead of in a thread pool, which the in-browser setup needs.
"""

import json
from urllib.parse import urlsplit, unquote


def _no_threads():
    import fastapi.routing, fastapi.dependencies.utils, starlette.concurrency

    async def run_in_threadpool(func, *args, **kwargs):
        return func(*args, **kwargs)

    for m in (fastapi.routing, fastapi.dependencies.utils, starlette.concurrency):
        if hasattr(m, "run_in_threadpool"):
            m.run_in_threadpool = run_in_threadpool
    try:
        import fastapi.concurrency as fc

        fc.run_in_threadpool = run_in_threadpool
    except Exception:
        pass


async def call(app, url, method="GET"):
    parts = urlsplit(url)
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "https",
        "path": unquote(parts.path),
        "raw_path": parts.path.encode(),
        "root_path": "",
        "query_string": parts.query.encode(),
        "headers": [(b"host", b"localhost"), (b"accept", b"*/*")],
        "client": ("127.0.0.1", 0),
        "server": ("localhost", 443),
    }
    sent = False

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": b"", "more_body": False}
        return {"type": "http.disconnect"}

    out = {"status": 500, "headers": [], "body": bytearray()}

    async def send(message):
        if message["type"] == "http.response.start":
            out["status"] = message["status"]
            out["headers"] = [
                (k.decode("latin-1"), v.decode("latin-1")) for k, v in message.get("headers", [])
            ]
        elif message["type"] == "http.response.body":
            out["body"] += message.get("body", b"")

    await app(scope, receive, send)
    return (out["status"], out["headers"], bytes(out["body"]))
