from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
import ipaddress
import logging
import os
import re
import threading
from typing import Any, Dict, Optional, Tuple
from urllib.parse import unquote_plus

import jwt
from fastapi import Request
from redis.asyncio import Redis

from app.auth import ALGORITHM
from app.services.assistant.assistant_rate_limit import load_assistant_rate_limit_policy


def _env_flag(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _parse_trusted_proxy_cidrs(raw_value: str) -> Tuple[ipaddress._BaseNetwork, ...]:
    cidrs: list[ipaddress._BaseNetwork] = []
    for chunk in (raw_value or "").split(","):
        candidate = chunk.strip()
        if not candidate:
            continue
        try:
            cidrs.append(ipaddress.ip_network(candidate, strict=False))
        except ValueError:
            continue
    return tuple(cidrs)


def _is_trusted_proxy_ip(ip_value: str, trusted_proxy_cidrs: Tuple[ipaddress._BaseNetwork, ...]) -> bool:
    if not ip_value or not trusted_proxy_cidrs:
        return False
    try:
        ip_obj = ipaddress.ip_address(ip_value)
    except ValueError:
        return False
    return any(ip_obj in network for network in trusted_proxy_cidrs)


def get_client_ip(
    request: Request,
    trusted_proxy_cidrs: Tuple[ipaddress._BaseNetwork, ...] = (),
) -> str:
    direct_ip = request.client.host if request.client and request.client.host else "unknown"
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded and (direct_ip == "unknown" or _is_trusted_proxy_ip(direct_ip, trusted_proxy_cidrs)):
        first_ip = forwarded.split(",")[0].strip()
        if first_ip:
            return first_ip
    return direct_ip


def _safe_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class SecurityIdentity:
    client_ip: str
    user_id: int | None = None
    company_id: int | None = None
    role: str | None = None
    is_authenticated: bool = False


@dataclass
class SecurityDecision:
    allowed: bool
    status_code: int = 200
    reason: Optional[str] = None
    event_type: Optional[str] = None
    error_code: Optional[str] = None
    retry_after: Optional[int] = None
    matched_rule: Optional[str] = None


@dataclass(frozen=True)
class RequestClassification:
    is_auth_attempt: bool = False
    is_assistant: bool = False


class RedisSecurityUnavailable(RuntimeError):
    pass


class SecurityControlCenter:
    _RATE_LIMIT_SCRIPT = """
    local current = redis.call('INCR', KEYS[1])
    if current == 1 then
        redis.call('EXPIRE', KEYS[1], tonumber(ARGV[1]))
    end
    local ttl = redis.call('TTL', KEYS[1])
    return {current, ttl}
    """

    def __init__(self) -> None:
        self.logger = logging.getLogger("resilytics.security")
        self.waf_enabled = _env_flag("WAF_ENABLED", True)
        self.rate_limit_enabled = _env_flag("RATE_LIMIT_ENABLED", True)
        self.window_seconds = max(1, _env_int("RATE_LIMIT_WINDOW_SECONDS", 60))
        self.max_ip_requests = max(1, _env_int("RATE_LIMIT_IP_REQUESTS_PER_WINDOW", _env_int("MAX_REQUESTS_PER_WINDOW", 300)))
        self.max_user_requests = max(1, _env_int("RATE_LIMIT_USER_REQUESTS_PER_WINDOW", 100))
        self.max_tenant_requests = max(1, _env_int("RATE_LIMIT_TENANT_REQUESTS_PER_WINDOW", 1000))
        self.max_auth_requests = max(1, _env_int("MAX_AUTH_REQUESTS_PER_WINDOW", 25))
        self.assistant_policy = load_assistant_rate_limit_policy()
        configured_max_content_length = _env_int("MAX_CONTENT_LENGTH_BYTES", 1024 * 1024 * 5)
        self.max_content_length = configured_max_content_length if configured_max_content_length > 0 else None
        configured_max_upload_content_length = _env_int("MAX_UPLOAD_CONTENT_LENGTH_BYTES", 1024 * 1024 * 50)
        self.max_upload_content_length = (
            configured_max_upload_content_length if configured_max_upload_content_length > 0 else self.max_content_length
        )
        self.max_inspected_body_bytes = max(1024, _env_int("WAF_BODY_INSPECTION_MAX_BYTES", 65536))
        self.trusted_proxy_cidrs = _parse_trusted_proxy_cidrs(os.getenv("TRUSTED_PROXY_CIDRS", ""))

        self._client_lock = threading.Lock()
        self._redis_client: Redis | None = None
        self._metrics_lock = threading.Lock()
        self._metrics: Dict[str, int] = defaultdict(int)

        self._waf_pattern = re.compile(
            r"(union\s+select|drop\s+table|insert\s+into|<script|%3cscript|"
            r"\.\./|%2e%2e%2f|\bor\b\s+1=1|sleep\(|benchmark\()",
            re.IGNORECASE,
        )
        self._malformed_payload_pattern = re.compile(r"\x00|%00", re.IGNORECASE)
        self._blocked_ua_tokens = ("sqlmap", "nikto", "nmap", "masscan", "acunetix")
        self._auth_paths = {"/api/v1/auth/login", "/api/v1/auth/login-json", "/api/v1/auth/demo-login"}
        self._large_upload_paths = {
            "/api/v1/onboarding/upload-preview",
            "/api/v1/onboarding/upload-validate",
            "/api/v1/onboarding/upload-run",
            "/api/v1/kpi/warehouse/upload-file",
            "/api/v1/kpi/warehouse/compare-current-with-baseline",
        }

    def _increment_metric(self, key: str, amount: int = 1) -> None:
        with self._metrics_lock:
            self._metrics[key] += amount

    def _create_redis_client(self) -> Redis:
        redis_url = os.getenv("REDIS_URL", "").strip()
        if not redis_url:
            raise RedisSecurityUnavailable("REDIS_URL is not configured.")
        return Redis.from_url(redis_url, decode_responses=True)

    def _get_redis_client(self) -> Redis:
        with self._client_lock:
            if self._redis_client is None:
                self._redis_client = self._create_redis_client()
            return self._redis_client

    def _normalize_path(self, request: Request) -> str:
        path = request.url.path.rstrip("/")
        return path or "/"

    def _classify_request(self, request: Request) -> RequestClassification:
        path = self._normalize_path(request).lower()
        return RequestClassification(
            is_auth_attempt=path in self._auth_paths,
            is_assistant=path.startswith("/api/v1/assistant") or path.startswith("/api/v2/assistant"),
        )

    def _resolve_identity(self, request: Request, client_ip: str) -> SecurityIdentity:
        header = (request.headers.get("authorization") or "").strip()
        if not header.lower().startswith("bearer "):
            return SecurityIdentity(client_ip=client_ip)

        token = header.split(" ", 1)[1].strip()
        if not token:
            return SecurityIdentity(client_ip=client_ip)

        jwt_secret = os.getenv("JWT_SECRET_KEY", "").strip()
        if not jwt_secret:
            return SecurityIdentity(client_ip=client_ip)

        try:
            payload = jwt.decode(token, jwt_secret, algorithms=[ALGORITHM])
        except jwt.InvalidTokenError:
            return SecurityIdentity(client_ip=client_ip)

        user_id = _safe_int(payload.get("sub"))
        company_id = _safe_int(payload.get("company_id"))
        role = payload.get("role")
        return SecurityIdentity(
            client_ip=client_ip,
            user_id=user_id,
            company_id=company_id,
            role=str(role) if role is not None else None,
            is_authenticated=user_id is not None,
        )

    async def _capture_request_body(self, request: Request) -> bytes:
        cached_body = getattr(request.state, "body", None)
        if isinstance(cached_body, bytes):
            return cached_body

        body = await request.body()
        request.state.body = body

        async def receive() -> dict[str, Any]:
            return {"type": "http.request", "body": body, "more_body": False}

        request._receive = receive  # type: ignore[attr-defined]
        return body

    def _resolve_max_content_length(self, request: Request, identity: SecurityIdentity) -> int | None:
        path = self._normalize_path(request).lower()
        if identity.is_authenticated and path in self._large_upload_paths:
            return self.max_upload_content_length
        return self.max_content_length

    async def _enforce_waf(self, request: Request, *, identity: SecurityIdentity) -> Optional[SecurityDecision]:
        if not self.waf_enabled:
            return None

        max_content_length = self._resolve_max_content_length(request, identity)
        content_length = request.headers.get("content-length")
        if content_length is not None and max_content_length is not None:
            try:
                if int(content_length) > max_content_length:
                    return SecurityDecision(
                        allowed=False,
                        status_code=413,
                        reason="Payload too large.",
                        event_type="waf_payload_too_large",
                        error_code="payload_too_large",
                        matched_rule="content_length_limit",
                    )
            except ValueError:
                return SecurityDecision(
                    allowed=False,
                    status_code=403,
                    reason="Request blocked by WAF policy.",
                    event_type="waf_blocked_malformed_payload",
                    error_code="request_blocked",
                    matched_rule="malformed_content_length",
                )

        user_agent = (request.headers.get("user-agent") or "").lower()
        if any(token in user_agent for token in self._blocked_ua_tokens):
            return SecurityDecision(
                allowed=False,
                status_code=403,
                reason="Request blocked by WAF policy.",
                event_type="waf_blocked_user_agent",
                error_code="request_blocked",
                matched_rule="hostile_user_agent",
            )

        candidate = f"{request.url.path}?{request.url.query}"
        decoded_candidate = unquote_plus(candidate)
        if self._waf_pattern.search(candidate) or self._waf_pattern.search(decoded_candidate):
            return SecurityDecision(
                allowed=False,
                status_code=403,
                reason="Request blocked by WAF policy.",
                event_type="waf_blocked_signature",
                error_code="request_blocked",
                matched_rule="path_or_query_signature",
            )

        body_required = request.method.upper() in {"POST", "PUT", "PATCH"}
        if not body_required:
            return None

        content_type = (request.headers.get("content-type") or "").lower()
        if "multipart/form-data" in content_type:
            return None
        if not any(token in content_type for token in ("application/json", "text/", "xml", "application/x-www-form-urlencoded")):
            return None

        body = await self._capture_request_body(request)
        if max_content_length is not None and len(body) > max_content_length:
            return SecurityDecision(
                allowed=False,
                status_code=413,
                reason="Payload too large.",
                event_type="waf_payload_too_large",
                error_code="payload_too_large",
                matched_rule="body_size_limit",
            )
        if len(body) > self.max_inspected_body_bytes:
            return None

        decoded_body = body.decode("utf-8", errors="ignore")
        if self._malformed_payload_pattern.search(decoded_body):
            return SecurityDecision(
                allowed=False,
                status_code=403,
                reason="Request blocked by WAF policy.",
                event_type="waf_blocked_malformed_payload",
                error_code="request_blocked",
                matched_rule="malformed_payload_signature",
            )
        if self._waf_pattern.search(decoded_body):
            return SecurityDecision(
                allowed=False,
                status_code=403,
                reason="Request blocked by WAF policy.",
                event_type="waf_blocked_signature",
                error_code="request_blocked",
                matched_rule="body_signature",
            )
        return None

    async def _increment_counter(self, *, key: str, window_seconds: int) -> tuple[int, int]:
        client = self._get_redis_client()
        try:
            raw = await client.eval(self._RATE_LIMIT_SCRIPT, 1, key, window_seconds)
        except Exception as exc:  # noqa: BLE001
            raise RedisSecurityUnavailable(str(exc)) from exc

        count = _safe_int(raw[0] if isinstance(raw, (list, tuple)) and raw else raw) or 0
        ttl_raw = raw[1] if isinstance(raw, (list, tuple)) and len(raw) > 1 else window_seconds
        ttl = max(1, _safe_int(ttl_raw) or window_seconds)
        return count, ttl

    def _build_rate_limit_decision(
        self,
        *,
        reason: str,
        event_type: str,
        metric_key: str,
        matched_rule: str,
        retry_after: int,
    ) -> SecurityDecision:
        self._increment_metric(metric_key)
        return SecurityDecision(
            allowed=False,
            status_code=429,
            reason=reason,
            event_type=event_type,
            error_code="rate_limit_exceeded",
            retry_after=retry_after,
            matched_rule=matched_rule,
        )

    async def _enforce_rate_limit(
        self,
        request: Request,
        *,
        identity: SecurityIdentity,
        classification: RequestClassification,
    ) -> Optional[SecurityDecision]:
        if not self.rate_limit_enabled:
            return None

        checks: list[tuple[str, int, str, str, str]] = []

        if classification.is_auth_attempt:
            checks.append(
                (
                    f"rate:auth:ip:{identity.client_ip}",
                    self.max_auth_requests,
                    "auth_rate_limit_blocks",
                    "rate_limit_auth",
                    "auth_ip_fixed_window",
                )
            )
        elif identity.is_authenticated:
            if identity.user_id is not None:
                checks.append(
                    (
                        f"rate:user:{identity.user_id}",
                        self.max_user_requests,
                        "user_rate_limit_blocks",
                        "rate_limit_user",
                        "user_fixed_window",
                    )
                )
            if identity.company_id is not None:
                checks.append(
                    (
                        f"rate:tenant:{identity.company_id}",
                        self.max_tenant_requests,
                        "tenant_rate_limit_blocks",
                        "rate_limit_tenant",
                        "tenant_fixed_window",
                    )
                )
            if classification.is_assistant and identity.user_id is not None:
                checks.append(
                    (
                        f"rate:assistant:user:{identity.user_id}",
                        self.assistant_policy.user_requests_per_window,
                        "assistant_rate_limit_blocks",
                        "rate_limit_assistant_user",
                        "assistant_user_fixed_window",
                    )
                )
            if classification.is_assistant and identity.company_id is not None:
                checks.append(
                    (
                        f"rate:assistant:tenant:{identity.company_id}",
                        self.assistant_policy.tenant_requests_per_window,
                        "assistant_rate_limit_blocks",
                        "rate_limit_assistant_tenant",
                        "assistant_tenant_fixed_window",
                    )
                )
        else:
            checks.append(
                (
                    f"rate:ip:{identity.client_ip}",
                    self.max_ip_requests,
                    "ip_rate_limit_blocks",
                    "rate_limit_ip",
                    "ip_fixed_window",
                )
            )

        for key, limit, metric_key, event_type, matched_rule in checks:
            count, retry_after = await self._increment_counter(key=key, window_seconds=self.window_seconds)
            if count > limit:
                return self._build_rate_limit_decision(
                    reason="Too many requests.",
                    event_type=event_type,
                    metric_key=metric_key,
                    matched_rule=matched_rule,
                    retry_after=retry_after,
                )
        return None

    def _handle_redis_failure(
        self,
        *,
        request: Request,
        identity: SecurityIdentity,
        classification: RequestClassification,
    ) -> Optional[SecurityDecision]:
        self._increment_metric("redis_security_degradation_events")
        self.logger.warning(
            "security_controls_degraded path=%s method=%s ip=%s user_id=%s company_id=%s",
            request.url.path,
            request.method,
            identity.client_ip,
            identity.user_id,
            identity.company_id,
        )

        if classification.is_auth_attempt:
            return SecurityDecision(
                allowed=False,
                status_code=503,
                reason="Authentication temporarily unavailable.",
                event_type="security_degraded_auth_fail_closed",
                error_code="security_service_unavailable",
                matched_rule="redis_unavailable_auth",
            )
        if classification.is_assistant and not identity.is_authenticated:
            return SecurityDecision(
                allowed=False,
                status_code=503,
                reason="Assistant temporarily unavailable.",
                event_type="security_degraded_assistant_fail_closed",
                error_code="security_service_unavailable",
                matched_rule="redis_unavailable_assistant",
            )
        return None

    async def evaluate_request(self, request: Request) -> SecurityDecision:
        self._increment_metric("total_requests")

        client_ip = get_client_ip(request, trusted_proxy_cidrs=self.trusted_proxy_cidrs)
        classification = self._classify_request(request)
        identity = self._resolve_identity(request, client_ip)
        request.state.security_identity = identity
        request.state.security_classification = classification

        waf_decision = await self._enforce_waf(request, identity=identity)
        if waf_decision is not None:
            self._increment_metric("WAF_blocks")
            self._increment_metric("blocked_waf")
            return waf_decision

        try:
            rate_decision = await self._enforce_rate_limit(
                request,
                identity=identity,
                classification=classification,
            )
        except RedisSecurityUnavailable:
            degraded_decision = self._handle_redis_failure(
                request=request,
                identity=identity,
                classification=classification,
            )
            if degraded_decision is not None:
                return degraded_decision
            self._increment_metric("allowed_requests")
            self._increment_metric("requests_allowed")
            return SecurityDecision(allowed=True)

        if rate_decision is not None:
            self._increment_metric("blocked_rate_limit")
            return rate_decision

        self._increment_metric("allowed_requests")
        self._increment_metric("requests_allowed")
        return SecurityDecision(allowed=True)

    def record_response(self, status_code: int) -> None:
        self._increment_metric(f"response_{status_code // 100}xx")

    def snapshot(self) -> Dict[str, int]:
        with self._metrics_lock:
            metrics = dict(self._metrics)
        for key in (
            "total_requests",
            "allowed_requests",
            "WAF_blocks",
            "auth_rate_limit_blocks",
            "user_rate_limit_blocks",
            "tenant_rate_limit_blocks",
            "assistant_rate_limit_blocks",
            "ip_rate_limit_blocks",
            "redis_security_degradation_events",
            "blocked_waf",
            "blocked_rate_limit",
        ):
            metrics.setdefault(key, 0)
        return {
            **metrics,
            "requests_total": metrics.get("total_requests", 0),
            "rate_limit_window_seconds": self.window_seconds,
            "max_ip_requests_per_window": self.max_ip_requests,
            "max_user_requests_per_window": self.max_user_requests,
            "max_tenant_requests_per_window": self.max_tenant_requests,
            "max_auth_requests_per_window": self.max_auth_requests,
            "max_upload_content_length_bytes": self.max_upload_content_length or 0,
            "assistant_user_requests_per_window": self.assistant_policy.user_requests_per_window,
            "assistant_tenant_requests_per_window": self.assistant_policy.tenant_requests_per_window,
        }


security_controls = SecurityControlCenter()
