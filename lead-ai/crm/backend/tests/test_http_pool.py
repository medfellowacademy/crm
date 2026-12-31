"""The Supabase clients must use thread-safe HTTP/1.1 pools, not one shared HTTP/2 connection."""

import threading

import http_pool

KEY = "eyJhbGciOiJIUzI1NiJ9.eyJyb2xlIjoiYW5vbiJ9.c2lnbmF0dXJl"


def _pool(client):
    return client._transport._pool


def test_database_and_storage_sessions_are_http1_with_a_big_keepalive_pool():
    assert http_pool.install() is True
    from supabase import create_client
    c = create_client("https://example.supabase.co", KEY)
    for session in (c.postgrest.session, c.storage.session):
        pool = _pool(session)
        assert pool._http2 is False and pool._http1 is True
        assert pool._max_connections == http_pool.MAX_CONNECTIONS
        assert pool._max_keepalive_connections == http_pool.KEEPALIVE_CONNECTIONS


def test_install_is_idempotent():
    assert http_pool.install() and http_pool.install()


def test_pool_is_shared_safely_across_threads():
    """Many threads building queries against the same client must not raise (the old HTTP/2 client
    shared one connection state machine between them)."""
    from supabase import create_client
    client = create_client("https://example.supabase.co", KEY)
    errors = []

    def work():
        try:
            for _ in range(50):
                client.table("leads").select("id").eq("status", "Hot").limit(1)
        except Exception as e:   # pragma: no cover - only on failure
            errors.append(e)

    threads = [threading.Thread(target=work) for _ in range(16)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == []


class _Flaky:
    """Stands in for the httpx client: fails the first `fails` sends."""
    def __init__(self, error, fails=1): self.error, self.fails, self.sent = error, fails, 0

    def send(self, request, **kw):
        self.sent += 1
        if self.sent <= self.fails:
            raise self.error
        return "ok"


def _send(method, error, fails=1):
    import httpx
    c = http_pool.retrying(_Flaky)(error, fails)
    try:
        return c.send(httpx.Request(method, "https://x.in/leads")), c.sent
    except httpx.HTTPError:
        return "failed", c.sent


def test_a_dropped_connection_is_retried_once_but_an_insert_is_never_sent_twice():
    import httpx
    gone = httpx.RemoteProtocolError("Server disconnected without sending a response.")
    assert _send("PATCH", gone) == ("ok", 2) and _send("GET", httpx.ReadError("reset")) == ("ok", 2)
    assert _send("PATCH", gone, fails=5) == ("failed", 2)
    assert _send("POST", gone) == ("failed", 1)
    assert _send("POST", httpx.ConnectError("refused")) == ("ok", 2)      # never reached the database
    assert _send("PATCH", httpx.ReadTimeout("slow")) == ("failed", 1)


def test_the_database_session_retries():
    http_pool.install()
    from supabase import create_client
    assert type(create_client("https://example.supabase.co", KEY).postgrest.session).__name__ == "Retrying"
