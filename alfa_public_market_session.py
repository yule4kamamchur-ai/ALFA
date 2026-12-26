"""Explicit PAPER-only bounded persistent HTTPS market session (no redirects/retries)."""
from __future__ import annotations

import http.client
import json
import queue
import ssl
import time
from threading import Event, Lock
from urllib.parse import urlsplit

HOST = "api.mexc.com"
MAX_BODY = 16_000_000
MIN_INTERVAL = .14
COOLDOWN = 15.


class MarketHTTPError(RuntimeError):
    def __init__(self, code):
        self.code = code
        super().__init__("MEXC HTTP status " + str(code))


class RateLimited(MarketHTTPError):
    def __init__(self, message):
        super().__init__(429)


class TimedConnection(http.client.HTTPSConnection):
    """Measure direct DNS+TCP and TLS separately. Standard certificate checks."""
    def __init__(self, timeout):
        super().__init__(HOST, timeout=timeout, context=ssl.create_default_context())
        self.tcp_ms = self.tls_ms = 0.
        create = self._create_connection
        def timed_tcp(*args, **kwargs):
            started = time.monotonic_ns()
            try:
                return create(*args, **kwargs)
            finally:
                self.tcp_ms = (time.monotonic_ns() - started) / 1e6
        self._create_connection = timed_tcp

    def connect(self):
        self.tcp_ms = self.tls_ms = 0.
        # No tunnel, proxy or caller-controlled destination.
        super(http.client.HTTPSConnection, self).connect()
        started = time.monotonic_ns()
        try:
            self.sock = self._context.wrap_socket(self.sock, server_hostname=HOST)
        finally:
            self.tls_ms = (time.monotonic_ns() - started) / 1e6


class MarketSession:
    """One shared bounded pool, reused across scanner worker-pool lifetimes.

    The runtime passes its existing common request lock and limiter. Explicit
    opt-in only; an HTTP/socket failure discards the socket without retry.
    """
    def __init__(self, allow_url, request_lock, next_request, update_next_request,
                 *, connection_factory=TimedConnection):
        self._allow_url = allow_url
        self._lock = request_lock
        self._next = next_request
        self._set_next = update_next_request
        self._factory = connection_factory
        self._pool = queue.LifoQueue(7)
        for _ in range(7):
            self._pool.put(None)
        self._blocked_until = 0.
        self._stopped = Event()
        self._closed = False
        self._metrics = []
        self._metric_lock = Lock()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        # Runtime's synchronous cycle joins all workers first.
        self._closed = True
        while not self._pool.empty():
            conn = self._pool.get_nowait()
            if conn is not None:
                try:conn.close()
                except OSError:pass

    def __call__(self, url: str, timeout: float = 7.) -> dict:
        parsed = urlsplit(self._allow_url(url))
        if parsed.scheme != "https" or parsed.netloc != HOST or parsed.fragment:
            raise ValueError("ALFA market origin only")
        if self._closed:
            raise RuntimeError("ALFA market session closed")
        started = time.monotonic_ns()
        conn = self._pool.get(timeout=timeout)
        retained = False
        path_parts=parsed.path.split("/")
        row = dict(kind=parsed.path.split("/")[4] if parsed.path.startswith("/api/v1/contract/") else "UNKNOWN",
                   pool_wait_ms=(time.monotonic_ns() - started) / 1e6, reused=False,
                   symbol=path_parts[5] if len(path_parts)==6 and path_parts[4]=="depth" else None,
                   dns_tcp_ms=0., tls_ms=0., limiter_wait_ms=None, wire_ms=None,
                   decode_ms=None, source_to_body_ms=None, source_to_receive_ms=None, status=None, error=None)
        try:
            with self._lock:
                if self._stopped.is_set() or time.monotonic() < self._blocked_until:
                    raise RateLimited("ALFA public origin cooldown")
            if conn is None:
                conn = self._factory(timeout)
            conn.timeout = timeout
            was = conn.sock
            if was is None:
                conn.connect()
                row.update(dns_tcp_ms=conn.tcp_ms, tls_ms=conn.tls_ms)
            else:
                conn.sock.settimeout(timeout)
            socket_before = conn.sock
            if socket_before is None:
                raise OSError("no connected TLS socket")
            req = parsed.path + ("?" + parsed.query if parsed.query else "")
            wait = time.monotonic_ns()
            with self._lock:
                if self._stopped.is_set() or time.monotonic() < self._blocked_until:
                    raise RateLimited("ALFA public origin cooldown")
                time.sleep(max(0., self._next() - time.monotonic()))
                if self._stopped.is_set() or time.monotonic() < self._blocked_until:
                    raise RateLimited("ALFA public origin cooldown")
                row["limiter_wait_ms"] = (time.monotonic_ns() - wait) / 1e6
                wire = time.monotonic_ns()
                try:
                    # Connect explicitly above; no transparent reconnect on
                    # a stale reused socket. Serialize actual request send.
                    conn.request("GET", req, headers={"User-Agent": "ALFA-PAPER/1",
                                 "Accept": "application/json", "Connection": "keep-alive"})
                    row["reused"] = was is not None and socket_before is was and conn.sock is was
                finally:
                    self._set_next(max(self._next(), time.monotonic() + MIN_INTERVAL))
            res = conn.getresponse()
            row["status"] = res.status
            if res.status == 429:
                # Publish immediately, even if a concurrent worker already
                # holds the rate-limiter lock sleeping. That worker sees the
                # event after its sleep, before any additional request send.
                self._cooldown()
                raise RateLimited("MEXC HTTP 429")
            if res.status != 200:
                raise MarketHTTPError(res.status)
            payload = res.read(MAX_BODY + 1)
            body_wall = time.time_ns() // 1_000_000
            body_done = time.monotonic_ns()
            row["wire_ms"] = (body_done - wire) / 1e6
            if len(payload) > MAX_BODY:
                raise ValueError("ALFA market response exceeds configured cap")
            if getattr(res,"length",None) not in (None,0):
                raise OSError("ALFA market response truncated")
            data = json.loads(payload)
            row["decode_ms"] = (time.monotonic_ns() - body_done) / 1e6
            if not isinstance(data, dict):
                raise ValueError("ALFA market response is not an object")
            if data.get("success") is False:
                if data.get("code") in (429,"429"):
                    self._cooldown()
                    raise RateLimited("MEXC API 429")
                raise RuntimeError("MEXC API rejection")
            source = (data.get("data") or {}).get("timestamp") if isinstance(data.get("data"), dict) else None
            if type(source) is int and 0 < source <= body_wall:
                row["source_to_body_ms"] = body_wall - source
                decoded_wall=time.time_ns() // 1_000_000
                if decoded_wall >= body_wall:
                    row["source_to_receive_ms"] = decoded_wall-source
            # A fully drained, still-open, exact socket is the only reusable one.
            retained = not res.will_close and conn.sock is socket_before
            return data
        except Exception as exc:
            row["error"] = type(exc).__name__
            raise
        finally:
            if not retained and conn is not None:
                try:conn.close()
                except OSError:pass
                conn = None
            self._pool.put(conn)
            with self._metric_lock:
                if len(self._metrics) < 100:
                    self._metrics.append(row)

    def can_request(self):
        """No new wire request after an observed rate-limit in this cycle."""
        return not self._closed and not self._stopped.is_set()

    def _cooldown(self):
        self._stopped.set()
        with self._lock:
            self._blocked_until = max(self._blocked_until, time.monotonic() + COOLDOWN)
            self._set_next(max(self._next(), self._blocked_until))

    def report(self):
        with self._metric_lock:
            return dict(version="ALFA_PUBLIC_MARKET_KEEPALIVE_V1",
                        observed=len(self._metrics), reused=sum(r["reused"] for r in self._metrics),
                        rows=[dict(r) for r in self._metrics],
                        source_clock_offset_ms=None,
                        source_to_body_is_not_rtt=True)
