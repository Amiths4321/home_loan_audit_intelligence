from datetime import datetime, timezone
import json
import logging
import re
import time
import uuid
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from src.security.audit_logger import log_security_event
from src.security.redaction import REDACTED_KEYS, sanitize_fields  # noqa: F401

logger = logging.getLogger("heronidp.ops")

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


class ObservabilityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        supplied_id = request.headers.get("X-Request-ID", "")
        req_id = supplied_id if _REQUEST_ID_RE.fullmatch(supplied_id) else str(uuid.uuid4())
        request.state.request_id = req_id
        start = time.perf_counter()

        try:
            response = await call_next(request)
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            route = request.scope.get("route")
            operation = f"{request.method} {getattr(route, 'path', '<unmatched>')}"
            outcome = "success" if response.status_code < 400 else "error"
            payload = sanitize_fields(
                {
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "request_id": req_id,
                    "operation": operation,
                    "outcome": outcome,
                    "status_code": response.status_code,
                    "duration_ms": duration_ms,
                }
            )
            if outcome == "success":
                logger.info(json.dumps(payload))
            else:
                logger.warning(json.dumps(payload))
            response.headers["X-Request-ID"] = req_id
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
            response.headers.setdefault("Referrer-Policy", "no-referrer")
            response.headers.setdefault("Cache-Control", "no-store")
            if response.status_code in {401, 403}:
                log_security_event(
                    "API_AUTHENTICATION_FAILURE" if response.status_code == 401 else "API_AUTHORIZATION_DENIED",
                    outcome="DENIED",
                    resource_type="API",
                    correlation_id=req_id,
                    details={
                        "method": request.method,
                        "route": getattr(route, "path", "<unmatched>"),
                        "status_code": response.status_code,
                    },
                )
            return response
        except Exception as exc:
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            route = request.scope.get("route")
            payload = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "request_id": req_id,
                "operation": f"{request.method} {getattr(route, 'path', '<unmatched>')}",
                "outcome": "exception",
                "exception_type": type(exc).__name__,
                "duration_ms": duration_ms,
            }
            logger.error(json.dumps(sanitize_fields(payload)))
            raise
