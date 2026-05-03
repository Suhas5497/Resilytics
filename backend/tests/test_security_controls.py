from __future__ import annotations

import asyncio
import ipaddress
import math
from typing import Callable

from starlette.requests import Request

from app.auth import create_access_token
from app.security_controls import SecurityControlCenter, get_client_ip


class FakeAsyncRedis:
    def __init__(self, *, now: Callable[[], float] | None = None, should_fail: bool = False) -> None:
        self._now = now or (lambda: 0.0)
        self._should_fail = should_fail
        self._store: dict[str, tuple[int, float]] = {}

    async def eval(self, _script: str, _numkeys: int, key: str, window_seconds: int):
        if self._should_fail:
            raise OSError("redis unavailable")

        current_time = float(self._now())
        count, expires_at = self._store.get(key, (0, current_time))
        if expires_at <= current_time:
            count = 0
            expires_at = current_time

        count += 1
        if expires_at <= current_time:
            expires_at = current_time + int(window_seconds)
        self._store[key] = (count, expires_at)
        ttl = max(1, math.ceil(expires_at - current_time))
        return [count, ttl]


def _request(
    path: str,
    *,
    query: str = "",
    ip: str = "127.0.0.1",
    method: str = "GET",
    user_agent: str = "pytest-agent",
    forwarded_for: str | None = None,
    authorization: str | None = None,
    content_type: str | None = None,
    body: bytes = b"",
) -> Request:
    headers = [(b"user-agent", user_agent.encode("utf-8"))]
    if forwarded_for:
        headers.append((b"x-forwarded-for", forwarded_for.encode("utf-8")))
    if authorization:
        headers.append((b"authorization", authorization.encode("utf-8")))
    if content_type:
        headers.append((b"content-type", content_type.encode("utf-8")))
    if body:
        headers.append((b"content-length", str(len(body)).encode("utf-8")))

    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "query_string": query.encode("utf-8"),
        "headers": headers,
        "client": (ip, 12345),
        "scheme": "http",
        "server": ("test", 80),
    }

    body_sent = False

    async def receive():
        nonlocal body_sent
        if body_sent:
            return {"type": "http.request", "body": b"", "more_body": False}
        body_sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(scope, receive)


def _with_fake_redis(control: SecurityControlCenter, fake_redis: FakeAsyncRedis) -> None:
    control._create_redis_client = lambda: fake_redis  # type: ignore[method-assign]


def test_waf_blocks_basic_signature(monkeypatch):
    monkeypatch.setenv("WAF_ENABLED", "true")
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")
    control = SecurityControlCenter()

    req = _request("/api/v1/kpi/snapshot", query="q=1%20UNION%20SELECT%20password")
    decision = asyncio.run(control.evaluate_request(req))
    assert not decision.allowed
    assert decision.status_code == 403


def test_auth_rate_limit_shared_across_instances(monkeypatch):
    monkeypatch.setenv("WAF_ENABLED", "false")
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("RATE_LIMIT_WINDOW_SECONDS", "60")
    monkeypatch.setenv("MAX_AUTH_REQUESTS_PER_WINDOW", "2")

    fake_redis = FakeAsyncRedis()
    control_a = SecurityControlCenter()
    control_b = SecurityControlCenter()
    _with_fake_redis(control_a, fake_redis)
    _with_fake_redis(control_b, fake_redis)

    req = _request("/api/v1/auth/login", method="POST")
    assert asyncio.run(control_a.evaluate_request(req)).allowed
    assert asyncio.run(control_b.evaluate_request(req)).allowed

    third = asyncio.run(control_a.evaluate_request(req))
    assert not third.allowed
    assert third.status_code == 429
    assert third.retry_after == 60


def test_tenant_rate_limit_applies_across_users(monkeypatch):
    monkeypatch.setenv("WAF_ENABLED", "false")
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("RATE_LIMIT_WINDOW_SECONDS", "60")
    monkeypatch.setenv("RATE_LIMIT_USER_REQUESTS_PER_WINDOW", "10")
    monkeypatch.setenv("RATE_LIMIT_TENANT_REQUESTS_PER_WINDOW", "2")

    fake_redis = FakeAsyncRedis()
    control = SecurityControlCenter()
    _with_fake_redis(control, fake_redis)

    token_one = create_access_token({"sub": "11", "company_id": 7, "role": "admin"})
    token_two = create_access_token({"sub": "12", "company_id": 7, "role": "admin"})
    token_three = create_access_token({"sub": "13", "company_id": 7, "role": "admin"})

    req_one = _request("/api/v2/executive/command-center", authorization=f"Bearer {token_one}")
    req_two = _request("/api/v2/executive/command-center", authorization=f"Bearer {token_two}")
    req_three = _request("/api/v2/executive/command-center", authorization=f"Bearer {token_three}")

    assert asyncio.run(control.evaluate_request(req_one)).allowed
    assert asyncio.run(control.evaluate_request(req_two)).allowed

    blocked = asyncio.run(control.evaluate_request(req_three))
    assert not blocked.allowed
    assert blocked.status_code == 429
    assert blocked.event_type == "rate_limit_tenant"


def test_assistant_v1_and_v2_use_shared_redis_limits(monkeypatch):
    monkeypatch.setenv("WAF_ENABLED", "false")
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("RATE_LIMIT_WINDOW_SECONDS", "60")
    monkeypatch.setenv("RATE_LIMIT_USER_REQUESTS_PER_WINDOW", "10")
    monkeypatch.setenv("RATE_LIMIT_TENANT_REQUESTS_PER_WINDOW", "10")
    monkeypatch.setenv("ASSISTANT_CHAT_RATE_LIMIT_PER_MIN", "2")
    monkeypatch.setenv("RATE_LIMIT_ASSISTANT_TENANT_REQUESTS_PER_WINDOW", "10")

    fake_redis = FakeAsyncRedis()
    control = SecurityControlCenter()
    _with_fake_redis(control, fake_redis)

    token = create_access_token({"sub": "42", "company_id": 9, "role": "admin"})
    v1_request = _request("/api/v1/assistant/chat", method="POST", authorization=f"Bearer {token}")
    v2_request = _request("/api/v2/assistant/ask-resilytics", method="POST", authorization=f"Bearer {token}")

    assert asyncio.run(control.evaluate_request(v1_request)).allowed
    assert asyncio.run(control.evaluate_request(v2_request)).allowed

    blocked = asyncio.run(control.evaluate_request(v1_request))
    assert not blocked.allowed
    assert blocked.status_code == 429
    assert blocked.event_type == "rate_limit_assistant_user"


def test_request_body_is_replayable_after_waf_inspection(monkeypatch):
    monkeypatch.setenv("WAF_ENABLED", "true")
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")
    control = SecurityControlCenter()

    body = b'{"message":"safe payload"}'
    req = _request(
        "/api/v1/assistant/chat",
        method="POST",
        content_type="application/json",
        body=body,
    )
    decision = asyncio.run(control.evaluate_request(req))

    assert decision.allowed
    assert asyncio.run(req.body()) == body
    assert req.state.body == body


def test_redis_failure_fails_closed_for_auth_and_open_for_business(monkeypatch):
    monkeypatch.setenv("WAF_ENABLED", "false")
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")

    control = SecurityControlCenter()
    _with_fake_redis(control, FakeAsyncRedis(should_fail=True))

    auth_request = _request("/api/v1/auth/login", method="POST")
    auth_decision = asyncio.run(control.evaluate_request(auth_request))
    assert not auth_decision.allowed
    assert auth_decision.status_code == 503

    business_request = _request("/api/v2/executive/command-center")
    business_decision = asyncio.run(control.evaluate_request(business_request))
    assert business_decision.allowed


def test_snapshot_reports_distributed_security_metrics(monkeypatch):
    monkeypatch.setenv("WAF_ENABLED", "false")
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("RATE_LIMIT_WINDOW_SECONDS", "60")
    monkeypatch.setenv("RATE_LIMIT_IP_REQUESTS_PER_WINDOW", "1")

    control = SecurityControlCenter()
    _with_fake_redis(control, FakeAsyncRedis())

    req = _request("/api/v1/kpi/snapshot")
    assert asyncio.run(control.evaluate_request(req)).allowed
    assert not asyncio.run(control.evaluate_request(req)).allowed

    snapshot = control.snapshot()

    assert snapshot["total_requests"] == 2
    assert snapshot["allowed_requests"] == 1
    assert snapshot["ip_rate_limit_blocks"] == 1
    assert snapshot["requests_total"] == 2
    assert snapshot["rate_limit_window_seconds"] == 60


def test_authenticated_upload_routes_use_larger_content_length_limit(monkeypatch):
    monkeypatch.setenv("WAF_ENABLED", "true")
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")
    monkeypatch.setenv("MAX_CONTENT_LENGTH_BYTES", str(1024 * 1024 * 5))
    monkeypatch.setenv("MAX_UPLOAD_CONTENT_LENGTH_BYTES", str(1024 * 1024 * 50))
    control = SecurityControlCenter()

    token = create_access_token({"sub": "42", "company_id": 9, "role": "admin"})
    large_body = b"a" * (1024 * 1024 * 6)

    upload_request = _request(
        "/api/v1/onboarding/upload-preview",
        method="POST",
        authorization=f"Bearer {token}",
        content_type="multipart/form-data; boundary=----pytest",
        body=large_body,
    )
    regular_request = _request(
        "/api/v1/assistant/chat",
        method="POST",
        authorization=f"Bearer {token}",
        content_type="application/json",
        body=large_body,
    )

    assert asyncio.run(control.evaluate_request(upload_request)).allowed

    blocked = asyncio.run(control.evaluate_request(regular_request))
    assert not blocked.allowed
    assert blocked.status_code == 413
    assert blocked.error_code == "payload_too_large"


def test_x_forwarded_for_ignored_for_untrusted_proxy():
    req = _request("/api/v1/kpi/snapshot", ip="203.0.113.8", forwarded_for="10.1.2.3")
    assert get_client_ip(req, trusted_proxy_cidrs=()) == "203.0.113.8"


def test_x_forwarded_for_used_for_trusted_proxy():
    trusted = (ipaddress.ip_network("203.0.113.0/24"),)
    req = _request("/api/v1/kpi/snapshot", ip="203.0.113.8", forwarded_for="10.1.2.3")
    assert get_client_ip(req, trusted_proxy_cidrs=trusted) == "10.1.2.3"
