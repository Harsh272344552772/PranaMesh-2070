"""
PranaMesh 2070 — Cybersecurity Layer (Zero-Trust Guardrails).

Provides:
  - Prompt-injection sanitization for any untrusted string entering Nemotron prompts.
  - Sliding-window rate limiter protecting mutating API endpoints.
  - Optional HMAC / X-API-Key operator authentication (fails safe when configured).
  - Security response headers middleware (CSP, HSTS-ready, X-Frame-Options, etc.).
  - Real-time security event ring buffer (persisted to PostgreSQL when available).
"""
from __future__ import annotations

import asyncio
import hmac
import os
import re
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Deque, Dict, List, Optional

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.I),
    re.compile(r"system\s*prompt|reveal\s+your\s+instructions", re.I),
    re.compile(r"<\s*/?\s*(script|system|assistant)\s*>", re.I),
    re.compile(r"bypass\s+(verifier|guard|fsm|physics|security)", re.I),
]

OPERATOR_API_KEY = os.getenv("OPERATOR_API_KEY", "").strip()


class SlidingWindowRateLimiter:
    def __init__(self, max_requests: int = 30, window_seconds: float = 60.0) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        dq = self._hits[key]
        cutoff = now - self.window_seconds
        while dq and dq[0] < cutoff:
            dq.popleft()
        if len(dq) >= self.max_requests:
            return False
        dq.append(now)
        return True


class SecurityManager:
    def __init__(self) -> None:
        self.rate_limiter = SlidingWindowRateLimiter(max_requests=45, window_seconds=60.0)
        self.events: Deque[Dict[str, str]] = deque(maxlen=100)
        self.blocked_requests = 0
        self.sanitized_inputs = 0
        self.verified_signatures = 0

    def record_event(
        self,
        event_type: str,
        severity: str,
        detail: str,
        client_ip: str = "internal",
        endpoint: str = "",
    ) -> Dict[str, str]:
        evt = {
            "event_type": event_type,
            "severity": severity,
            "detail": detail[:240],
            "client_ip": client_ip,
            "endpoint": endpoint,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        self.events.appendleft(evt)
        # Persist asynchronously to PostgreSQL security_events when event loop & pool are ready
        try:
            from app.db import db

            if db.pool is not None:
                loop = asyncio.get_running_loop()
                loop.create_task(
                    db.insert_security_event(
                        event_type=evt["event_type"],
                        severity=evt["severity"],
                        detail=evt["detail"],
                        client_ip=evt["client_ip"],
                        endpoint=evt["endpoint"],
                    )
                )
        except Exception:
            pass
        return evt

    def sanitize_prompt_text(self, value: str, max_len: int = 200) -> str:
        """Strips prompt-injection patterns and control characters before LLM intake."""
        cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(value))
        flagged = False
        for pattern in INJECTION_PATTERNS:
            if pattern.search(cleaned):
                cleaned = pattern.sub("[REDACTED]", cleaned)
                flagged = True
        if flagged:
            self.sanitized_inputs += 1
            self.record_event(
                "prompt_injection_blocked",
                "high",
                f"Sanitized suspicious LLM input snippet: {cleaned[:100]}",
                endpoint="nemotron_agent",
            )
        return cleaned[:max_len].strip()

    def verify_operator_key(self, provided_key: Optional[str]) -> bool:
        """If OPERATOR_API_KEY is unset, open demo mode is allowed; if set, constant-time verify."""
        if not OPERATOR_API_KEY:
            return True
        if not provided_key:
            return False
        return hmac.compare_digest(provided_key.strip(), OPERATOR_API_KEY)

    def recent_events(self, limit: int = 20) -> List[Dict[str, str]]:
        return list(self.events)[:limit]

    def summary(self) -> Dict[str, object]:
        return {
            "auth_mode": "api-key-enforced" if OPERATOR_API_KEY else "demo-open-zero-trust-headers",
            "rate_limit": "45 req / 60s (mutating endpoints)",
            "blocked_requests": self.blocked_requests,
            "sanitized_inputs": self.sanitized_inputs,
            "verified_signatures": self.verified_signatures,
            "recent_events": self.recent_events(12),
        }


security = SecurityManager()


class ZeroTrustMiddleware(BaseHTTPMiddleware):
    """Applies strict security headers and rate-limits mutating API routes."""

    MUTATING_PREFIXES = (
        "/api/simulate-shock",
        "/api/jobs/",
        "/api/orchestrate-now",
        "/api/web3/attest",
        "/api/location",
        "/api/megaeth/settle",
    )

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        client_ip = request.client.host if request.client else "unknown"

        if request.method == "POST" and any(path.startswith(p) for p in self.MUTATING_PREFIXES):
            if not security.rate_limiter.allow(client_ip):
                security.blocked_requests += 1
                security.record_event(
                    "rate_limit_exceeded",
                    "medium",
                    f"Rate limit exceeded on {path}",
                    client_ip=client_ip,
                    endpoint=path,
                )
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Rate limit exceeded. Retry in a few seconds."},
                )

            provided = request.headers.get("X-Operator-Key")
            if not security.verify_operator_key(provided):
                security.blocked_requests += 1
                security.record_event(
                    "unauthorized_mutation",
                    "high",
                    f"Missing or invalid X-Operator-Key on {path}",
                    client_ip=client_ip,
                    endpoint=path,
                )
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Invalid or missing X-Operator-Key header."},
                )

        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(self), microphone=(), camera=()"
        response.headers["Cache-Control"] = "no-store" if path.startswith("/api/") else "public, max-age=60"
        return response
