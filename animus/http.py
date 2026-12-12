"""The HTTP server: a small router over http.server. Modules in animus/api/ register their handlers with @route."""
from __future__ import annotations

import hashlib
import json
import re
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from . import db

ROUTES = []   # [(method, compiled pattern, converters, handler)] in registration order
CONVERTERS = {"int": (r"\d+", int), "str": (r"[^/]+", str), "path": (r".+", str)}


class Response:
    """A reply with a body that isn't plain JSON (or that needs its own status or headers)."""

    def __init__(self, status=200, body=b"", ctype="application/json", headers=None):
        self.status, self.body, self.ctype, self.headers = status, body, ctype, dict(headers or {})


class ApiError(Exception):
    """Answered as {"error": message} with this status."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


class Request:
    def __init__(self, method, path, query, params, headers, body):
        self.method, self.path, self.query, self.params, self.headers, self.body = method, path, query, params, headers, body

    def json(self):
        """The body as JSON; an empty body is {}."""
        try:
            return json.loads(self.body or b"{}")
        except ValueError:
            raise ApiError(400, "bad request")


def _compile(pattern):
    conv = {}

    def part(m):
        kind, name = (m.group(1) or "str"), m.group(2)
        regex, fn = CONVERTERS[kind]
        conv[name] = fn
        return f"(?P<{name}>{regex})"

    rx = re.sub(r"<(?:(\w+):)?(\w+)>", part, re.escape(pattern).replace(r"\<", "<").replace(r"\>", ">"))
    return re.compile("^" + rx + "$"), conv


def route(method, pattern):
    """Register `fn(req)` for METHOD and a path pattern like /api/shows/<int:id> or /web/<path:rest>."""
    rx, conv = _compile(pattern)

    def deco(fn):
        ROUTES.append((method.upper(), rx, conv, fn))
        return fn
    return deco


def find(method, path):
    """(handler, params) for a request, or (None, None)."""
    for m, rx, conv, fn in ROUTES:
        if m != method:
            continue
        hit = rx.match(path)
        if hit:
            return fn, {k: conv[k](v) for k, v in hit.groupdict().items()}
    return None, None


def json_response(status, value):
    return Response(status, json.dumps(value).encode(), "application/json", {"Cache-Control": "no-store"})


def error(status, message):
    return json_response(status, {"error": message})


def image_response(req, data, ctype, extra=None):
    """Images are re-asked for on every page draw; an ETag turns the repeats into tiny 304s (1.x send_image)."""
    tag = '"%s"' % hashlib.sha1(data).hexdigest()
    if req.headers.get("If-None-Match") == tag:
        return Response(304, b"", None, {"ETag": tag, "Cache-Control": "no-cache"})
    return Response(200, data, ctype, {"ETag": tag, "Cache-Control": "no-cache", **(extra or {})})


def dispatch(req):
    """Run the handler for a request and turn what it returns (or raises) into a Response."""
    fn, params = find(req.method, req.path)
    if fn is None:
        return error(404, "not found")
    req.params = params
    try:
        out = fn(req)
    except ApiError as e:
        return error(e.status, e.message)
    except ValueError:
        traceback.print_exc()   # the answer stays short; the console shows where it came from
        return error(400, "bad request")
    except Exception as e:   # AniList or another site failing: a plain message, not a crash
        traceback.print_exc()
        return error(503 if req.method == "GET" else 400, str(e) or type(e).__name__)
    if isinstance(out, Response):
        return out
    return json_response(200, out)


MAX_BODY = 256 * 1024 * 1024   # above the largest accepted upload (a 200 MB restore)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _handle(self):
        try:
            self._answer()
        finally:
            db.close()   # every request runs on its own thread: close its connection, or one leaks per request

    def _answer(self):
        url = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query, keep_blank_values=True).items()}
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0:
            self.close_connection = True   # the body can't be read, so this connection can't be reused
            return self.send(error(400, "bad request"))
        if length > MAX_BODY:
            self.close_connection = True   # not read, so the connection can't be reused
            return self.send(error(413, "That file is too big."))
        body = self.rfile.read(length) if length else b""
        req = Request(self.command, unquote(url.path), query, {}, self.headers, body)
        self.send(dispatch(req))

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _handle

    def send(self, resp):
        self.send_response(resp.status)
        if resp.ctype:
            self.send_header("Content-Type", resp.ctype)
        if resp.status != 304:
            self.send_header("Content-Length", str(len(resp.body)))
        for k, v in resp.headers.items():
            self.send_header(k, v)
        self.end_headers()
        if resp.status != 304:
            self.wfile.write(resp.body)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        # The browser closed a connection while we were answering (a reload, a closed tab). Not an error.
        if isinstance(sys.exc_info()[1], ConnectionError):
            return
        super().handle_error(request, client_address)
