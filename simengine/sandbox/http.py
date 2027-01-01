"""The sandbox over local HTTP, for an agent stack that is not written in Python.

`serve(session)` starts a small server on 127.0.0.1 that exposes one session:

    GET  /.well-known/ucp                     what this store offers, and a plain statement of what it is not
    GET  /briefing                            what the agent is told first, and the tools with their schemas
    POST /tools/<name>                        any tool, arguments as a JSON body
    GET  /catalog/search?cursor=              the same as the tool search_catalog
    GET  /catalog/products/<id>               get_product
    POST /checkout-sessions                   create_checkout  (body: product_id, option_id)
    POST /checkout-sessions/<id>/complete     complete_checkout
    GET  /inbox, GET /inbox/<id>              list_inbox, read_message
    GET  /result                              whether the turn has ended, the move, the trace

The paths are shaped after the public protocols' REST bindings. This is not a
conformant merchant endpoint: it has no capability negotiation, no payment
step and no signatures, and it binds to the local machine only. A consumer
app cannot be pointed at it.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .agents import first_message
from .world import SHAPED_AFTER, Session


def profile(session: Session) -> dict:
    """The store's profile document, served at `/.well-known/ucp`. It says plainly that this is a sandbox."""
    caps = ["dev.ucp.shopping.catalog", "dev.ucp.shopping.checkout"] if session.kind != "gatekeep" else []
    return {"ucp": {"version": SHAPED_AFTER["ucp"], "services": {"dev.ucp.shopping": {"transport": "rest"}},
                    "capabilities": [{"name": c} for c in caps]},
            "shaped_after": SHAPED_AFTER,
            "note": "A simulation sandbox shaped after the public shopping protocols. Not a conformant "
                    "endpoint: no capability negotiation, no payment handlers, no signatures."}


def _handler(session: Session, lock: threading.Lock):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):                    # quiet: the trace is in the session
            pass

        def _send(self, data, status: int = 200):
            body = json.dumps(data, sort_keys=True, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _tool(self, name: str, args: dict):
            with lock:
                out = session.call(name, args)
            self._send(out, 400 if "error" in out else 200)

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if not n:
                return {}
            try:
                data = json.loads(self.rfile.read(n).decode())
            except ValueError:
                return {}
            return data if isinstance(data, dict) else {}

        def do_GET(self):
            url = urlparse(self.path)
            parts = [p for p in url.path.split("/") if p]
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            if url.path == "/.well-known/ucp":
                return self._send(profile(session))
            if parts == ["briefing"]:
                return self._send({"kind": session.kind, "first_message": first_message(session),
                                   "briefing": session.briefing,
                                   "tools": [{"name": t.name, "description": t.description, "ends_the_turn": t.ends,
                                              "parameters": t.clean_params()} for t in session.tools]})
            if parts == ["result"]:
                with lock:
                    return self._send({"done": session.done, "move": session.result().to_dict() if session.done
                                       else None, "trace": [[n, a, ok] for n, a, ok in session.trace]})
            if parts == ["catalog", "search"]:
                return self._tool("search_catalog", {"cursor": query["cursor"]} if query.get("cursor") else {})
            if len(parts) == 3 and parts[:2] == ["catalog", "products"]:
                return self._tool("get_product", {"id": parts[2]})
            if parts == ["inbox"]:
                return self._tool("list_inbox", {})
            if len(parts) == 2 and parts[0] == "inbox":
                return self._tool("read_message", {"id": parts[1]})
            self._send({"error": {"code": "not_found", "message": "no such path"}}, 404)

        def do_POST(self):
            parts = [p for p in urlparse(self.path).path.split("/") if p]
            body = self._body()
            if len(parts) == 2 and parts[0] == "tools":
                return self._tool(parts[1], body)
            if parts == ["checkout-sessions"]:
                return self._tool("create_checkout", body)
            if len(parts) == 3 and parts[0] == "checkout-sessions" and parts[2] == "complete":
                return self._tool("complete_checkout", dict(body, id=parts[1]))
            self._send({"error": {"code": "not_found", "message": "no such path"}}, 404)

    return Handler


def serve(session: Session, host: str = "127.0.0.1", port: int = 0):
    """Start serving `session` on a background thread. Returns (server, base url). Stop with server.shutdown()."""
    server = ThreadingHTTPServer((host, port), _handler(session, threading.Lock()))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://{host}:{server.server_address[1]}"
