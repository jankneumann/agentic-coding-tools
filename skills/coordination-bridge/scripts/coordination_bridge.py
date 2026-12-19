"""Transport-aware HTTP bridge for coordinator capability hooks.

This module keeps Web/Cloud coordination wiring stable for skill scripts.
Helpers return normalized dictionaries and degrade to ``status="skipped"``
when coordinator access is unavailable.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import logging
import os
import re
import uuid
from typing import TYPE_CHECKING, Any
from urllib import error as url_error
from urllib import parse as url_parse
from urllib import request as url_request

if TYPE_CHECKING:
    # Python 3.11+ syntax (NotRequired/TypeAlias): type-checking only, never at
    # runtime, because skills run this module with bare python3 (design D3).
    from _generated.features_models import (
        FeatureConflictsRequest,
        FeatureDeregisterRequest,
        FeatureRegisterRequest,
    )

logger = logging.getLogger(__name__)


def _load_generated(name: str) -> Any:
    """Load a module from ``_generated/`` beside this file.

    Loaded by file location rather than ``import _generated...`` because many
    callers load this bridge by path without putting its directory on
    ``sys.path``. Regenerate with ``generate_bindings.py``; never edit by hand.
    """
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_generated", f"{name}.py")
    spec = importlib.util.spec_from_file_location(f"_generated.{name}", path)
    assert spec is not None and spec.loader is not None, path
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# operationId -> Operation(method, path, path_params, requires_api_key, ...),
# generated from openspec/contracts/agent-coordinator/openapi/features.yaml.
_FEATURE_OPERATIONS: dict[str, Any] = _load_generated("features_operations").OPERATIONS

DEFAULT_TIMEOUT_SECONDS = float(os.environ.get("COORDINATION_HTTP_TIMEOUT", "1.5"))

_HTTP_URL_ENV_KEYS = (
    "COORDINATION_API_URL",
    "COORDINATOR_HTTP_URL",
    "AGENT_COORDINATOR_API_URL",
    "AGENT_COORDINATOR_HTTP_URL",
)
_API_KEY_ENV_KEYS = (
    "COORDINATION_API_KEY",
    "COORDINATOR_API_KEY",
)

# Cloudflare Access service-token env vars. When the coordinator is fronted by a
# Cloudflare Access application, cloud agents authenticate to the edge with a
# service token (client id + secret); Cloudflare validates it and injects a
# signed assertion for the origin to verify. These are separate from and
# complementary to the coordinator's own COORDINATION_API_KEY.
_CF_ACCESS_ID_ENV = "CF_ACCESS_CLIENT_ID"
_CF_ACCESS_SECRET_ENV = "CF_ACCESS_CLIENT_SECRET"

_CAPABILITY_FLAGS = (
    "CAN_LOCK",
    "CAN_QUEUE_WORK",
    "CAN_HANDOFF",
    "CAN_MEMORY",
    "CAN_GUARDRAILS",
    "CAN_FEATURE_REGISTRY",
    "CAN_MERGE_QUEUE",
    "CAN_ISSUES",
    "CAN_CODE_SEARCH",
    "CAN_MESSAGE",
)

_CAPABILITY_PROBES: dict[str, list[tuple[str, str, dict[str, Any] | None]]] = {
    # Empty payload intentionally triggers 422 on healthy endpoints and avoids
    # creating side effects during detection.
    "CAN_LOCK": [("POST", "/locks/acquire", {})],
    "CAN_QUEUE_WORK": [("POST", "/work/claim", {})],
    "CAN_HANDOFF": [("POST", "/handoffs/write", {})],
    "CAN_MEMORY": [("POST", "/memory/query", {})],
    "CAN_GUARDRAILS": [("POST", "/guardrails/check", {})],
    "CAN_FEATURE_REGISTRY": [
        (
            _FEATURE_OPERATIONS["listActiveFeatures"].method,
            _FEATURE_OPERATIONS["listActiveFeatures"].path,
            None,
        )
    ],
    "CAN_MERGE_QUEUE": [("GET", "/merge-queue", None)],
    # Read-only list with empty filter — returns 200 on healthy deployments,
    # 404 when the issues feature isn't deployed.
    "CAN_ISSUES": [("POST", "/issues/list", {})],
    # An empty receipt answers 422 when messaging is on and 404
    # (`messaging_disabled`) when it is off, and records nothing either way.
    "CAN_MESSAGE": [("POST", "/messages/delivered", {})],
}

_HANDOFF_WRITE_ENDPOINTS: list[tuple[str, str]] = [
    ("POST", "/handoffs/write"),
]
_HANDOFF_READ_ENDPOINTS: list[tuple[str, str]] = [
    ("POST", "/handoffs/read"),
]
_CODE_SEARCH_STATUS_FIELDS = {
    "available",
    "state",
    "reason",
    "usable_index_count",
}

# --- semantic code search (ri-03 query surface, ri-12 client) ---------------
#
# The coordinator answers POST /search/code with a discriminated
# ``CodeSearchResponse`` (``agent-coordinator/src/code_search.py``). Exactly one
# of its states -- ``ready`` -- means "these results describe the revision you
# asked about". Every other state, including one a future coordinator adds,
# means "do not use these as current". The tables below encode that as a total
# function so the fail-closed decision cannot be forgotten at a call site.
CODE_SEARCH_PATH = "/search/code"

_CODE_SEARCH_READY_STATE = "ready"

# ri-12 design D8: the four fallback triggers, keyed by wire state.
_CODE_SEARCH_STATE_FALLBACKS: dict[str, tuple[str, str]] = {
    "not_indexed": ("stale", "revision_not_indexed"),
    "revision_mismatch": ("mismatched", "index_revision_differs"),
    "scope_rejected": ("out_of_scope", "scope_rejected"),
    "not_configured": ("unavailable", "service_unavailable"),
    "unavailable": ("unavailable", "service_unavailable"),
}
# A state this client does not recognize is never an empty success.
_CODE_SEARCH_UNKNOWN_STATE_FALLBACK = ("unavailable", "unknown_state")

# Transport-level outcomes carry a fallback too, so a caller can rely on the
# single rule "fallback is None means the results are injectable".
_CODE_SEARCH_REASON_FALLBACKS: dict[str, str] = {
    "capability_absent": "capability_absent",
    "route_unavailable": "service_unavailable",
    "service_overloaded": "service_overloaded",
    "service_error": "service_overloaded",
}
_CODE_SEARCH_DEFAULT_FALLBACK_REASON = "bridge_failed"

_CODE_SEARCH_STATUS_REASONS: dict[int, str] = {
    401: "unauthorized",
    403: "forbidden",
    404: "route_unavailable",
    422: "invalid_request",
    429: "service_overloaded",
}


# SSRF Protection: URL Allowlist
#
# By default, only localhost addresses are allowed for coordinator URLs.
# For cloud deployments (e.g., Railway, Cloudflare custom domains), add
# external hostnames via the COORDINATION_ALLOWED_HOSTS environment variable.
#
# Format: comma-separated hostnames (no scheme, no port)
# Exact:    COORDINATION_ALLOWED_HOSTS=your-app.railway.app
# Wildcard: COORDINATION_ALLOWED_HOSTS=*.yourdomain.com
# Mixed:    COORDINATION_ALLOWED_HOSTS=*.yourdomain.com,specific.railway.app
#
# Wildcard entries (*.domain.com) match any subdomain (coord.domain.com,
# mcp.domain.com) but NOT the bare domain itself (domain.com).
#
# The _validate_url() function merges COORDINATION_ALLOWED_HOSTS with the
# built-in localhost allowlist. Requests to unlisted hosts are blocked.
_ALLOWED_SCHEMES = {"http", "https"}
_ALLOWED_HOSTS = {"localhost", "127.0.0.1", "::1"}


def _validate_url(url: str) -> str | None:
    """Validate that a URL targets an allowed scheme and host.

    Returns the validated URL or ``None`` if the URL is not allowed.
    Only ``http``/``https`` schemes targeting localhost (or an explicitly
    configured ``COORDINATION_ALLOWED_HOSTS`` list) are permitted, which
    prevents SSRF when the URL originates from environment variables.
    """
    try:
        parsed = url_parse.urlparse(url)
    except ValueError:
        return None

    if parsed.scheme not in _ALLOWED_SCHEMES:
        return None

    hostname = (parsed.hostname or "").lower()
    if not hostname:
        return None

    extra_hosts_raw = os.environ.get("COORDINATION_ALLOWED_HOSTS", "").strip()
    allowed = set(_ALLOWED_HOSTS)
    wildcards: list[str] = []
    if extra_hosts_raw:
        for entry in extra_hosts_raw.split(","):
            entry = entry.strip().lower()
            if not entry:
                continue
            if entry.startswith("*."):
                wildcards.append(entry[1:])  # store ".domain.com"
            else:
                allowed.add(entry)

    if hostname in allowed:
        return url

    # Check wildcard patterns: *.domain.com matches sub.domain.com
    for suffix in wildcards:
        if hostname.endswith(suffix) and hostname != suffix.lstrip("."):
            return url

    return None


def _coordinator_state(
    *,
    available: bool,
    transport: str,
    http_url: str | None,
    reason: str | None = None,
    flags: dict[str, bool] | None = None,
) -> dict[str, Any]:
    capability_flags = {name: False for name in _CAPABILITY_FLAGS}
    if flags:
        capability_flags.update(flags)

    response: dict[str, Any] = {
        "status": "ok" if available else "skipped",
        "COORDINATOR_AVAILABLE": available,
        "COORDINATION_TRANSPORT": transport,
        "http_url": http_url,
        "reason": reason,
    }
    response.update(capability_flags)
    response["capabilities"] = {
        "lock": response["CAN_LOCK"],
        "queue_work": response["CAN_QUEUE_WORK"],
        "handoff": response["CAN_HANDOFF"],
        "memory": response["CAN_MEMORY"],
        "guardrails": response["CAN_GUARDRAILS"],
        "feature_registry": response["CAN_FEATURE_REGISTRY"],
        "merge_queue": response["CAN_MERGE_QUEUE"],
        "code_search": response["CAN_CODE_SEARCH"],
        "message": response["CAN_MESSAGE"],
    }
    return response


def _resolve_http_url(http_url: str | None = None) -> str | None:
    if http_url:
        candidate = http_url.rstrip("/")
        return _validate_url(candidate)

    for key in _HTTP_URL_ENV_KEYS:
        value = os.environ.get(key, "").strip()
        if value:
            candidate = value.rstrip("/")
            validated = _validate_url(candidate)
            if validated:
                return validated

    rest_port = os.environ.get("AGENT_COORDINATOR_REST_PORT", "3000").strip()
    if not rest_port:
        return None
    if not rest_port.isdigit() or not (1 <= int(rest_port) <= 65535):
        return None
    return f"http://localhost:{rest_port}"


def _resolve_api_key(api_key: str | None = None) -> str | None:
    if api_key:
        return api_key
    for key in _API_KEY_ENV_KEYS:
        value = os.environ.get(key, "").strip()
        if value:
            return value
    return None


def _cf_access_headers() -> dict[str, str]:
    """Return Cloudflare Access service-token headers when both are configured.

    Returns an empty dict when the token is not set, so direct (non-Cloudflare)
    coordinator access is unaffected.
    """
    client_id = os.environ.get(_CF_ACCESS_ID_ENV, "").strip()
    client_secret = os.environ.get(_CF_ACCESS_SECRET_ENV, "").strip()
    if client_id and client_secret:
        return {
            "CF-Access-Client-Id": client_id,
            "CF-Access-Client-Secret": client_secret,
        }
    return {}


def _decode_payload(raw_body: bytes) -> Any:
    if not raw_body:
        return {}
    text = raw_body.decode("utf-8", errors="replace")
    if not text:
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"raw": text}


def _http_request(
    *,
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
    http_url: str | None = None,
    api_key: str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    if not http_url:
        return {"status_code": None, "data": None, "error": "missing_http_url"}

    normalized_path = path if path.startswith("/") else f"/{path}"
    target_url = f"{http_url}{normalized_path}"

    if _validate_url(target_url) is None:
        return {"status_code": None, "data": None, "error": "url_not_allowed"}
    headers = {"Accept": "application/json", "User-Agent": "agentic-coding-tools/0.1"}
    body: bytes | None = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode("utf-8")
    if api_key:
        headers["X-API-Key"] = api_key
    headers.update(_cf_access_headers())

    request_obj = url_request.Request(
        target_url,
        data=body,
        headers=headers,
        method=method.upper(),
    )

    try:
        with url_request.urlopen(request_obj, timeout=timeout) as response:
            response_body = response.read()
            return {
                "status_code": response.getcode(),
                "data": _decode_payload(response_body),
                "error": None,
            }
    except url_error.HTTPError as exc:
        response_body = exc.read() if hasattr(exc, "read") else b""
        return {
            "status_code": exc.code,
            "data": _decode_payload(response_body),
            "error": str(exc),
        }
    except (url_error.URLError, TimeoutError, OSError, ValueError) as exc:
        return {"status_code": None, "data": None, "error": str(exc)}


class CoordinatorHttpClient:
    """Raw coordinator HTTP calls for scripts outside the ``try_*`` operations.

    ``request`` returns ``{"status_code", "data", "error"}`` and carries the
    SSRF host allowlist and the Cloudflare Access headers of ``_http_request``.
    Raises ``ValueError`` when no allowed coordinator URL resolves.
    """

    def __init__(
        self,
        http_url: str | None = None,
        api_key: str | None = None,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        url = _resolve_http_url(http_url)
        if not url:
            raise ValueError(
                "no allowed coordinator URL "
                "(set COORDINATION_API_URL and COORDINATION_ALLOWED_HOSTS)"
            )
        self.http_url = url
        self._api_key = _resolve_api_key(api_key)
        self.timeout = timeout

    def request(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        return _http_request(
            method=method,
            path=path,
            payload=payload,
            http_url=self.http_url,
            api_key=self._api_key,
            timeout=self.timeout,
        )


def _probe_capability(
    *,
    probes: list[tuple[str, str, dict[str, Any] | None]],
    http_url: str,
    api_key: str | None,
) -> bool:
    for method, path, payload in probes:
        response = _http_request(
            method=method,
            path=path,
            payload=payload,
            http_url=http_url,
            api_key=api_key,
        )
        status_code = response["status_code"]
        if status_code is None:
            continue
        if status_code in (401, 403, 404):
            continue
        if status_code >= 500:
            continue
        # 2xx, 4xx validation, and 405 all indicate route availability.
        return True
    return False


def _is_code_search_ready(payload: object) -> bool:
    """Validate the exact ready variant of the v2 code-search status contract."""
    if not isinstance(payload, dict) or set(payload) != _CODE_SEARCH_STATUS_FIELDS:
        return False
    usable_index_count = payload.get("usable_index_count")
    return (
        payload.get("available") is True
        and payload.get("state") == "ready"
        and payload.get("reason") == "ready"
        and type(usable_index_count) is int
        and usable_index_count >= 1
    )


def _probe_code_search_status(*, http_url: str, api_key: str | None) -> bool:
    response = _http_request(
        method="GET",
        path="/search/code/status",
        http_url=http_url,
        api_key=api_key,
    )
    return response["status_code"] == 200 and _is_code_search_ready(response["data"])


def detect_coordination(
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Detect coordinator HTTP reachability and capability flags."""
    resolved_url = _resolve_http_url(http_url)
    if not resolved_url:
        return _coordinator_state(
            available=False,
            transport="none",
            http_url=None,
            reason="missing_http_url",
        )

    health_response = _http_request(
        method="GET",
        path="/health",
        http_url=resolved_url,
        timeout=DEFAULT_TIMEOUT_SECONDS,
    )
    health_status = health_response["status_code"]
    if health_status is None:
        return _coordinator_state(
            available=False,
            transport="none",
            http_url=resolved_url,
            reason="health_unreachable",
        )
    if health_status == 404 or health_status >= 500:
        return _coordinator_state(
            available=False,
            transport="none",
            http_url=resolved_url,
            reason=f"health_status_{health_status}",
        )

    resolved_api_key = _resolve_api_key(api_key)
    flags = {
        name: _probe_capability(
            probes=probes,
            http_url=resolved_url,
            api_key=resolved_api_key,
        )
        for name, probes in _CAPABILITY_PROBES.items()
    }
    flags["CAN_CODE_SEARCH"] = _probe_code_search_status(
        http_url=resolved_url,
        api_key=resolved_api_key,
    )

    return _coordinator_state(
        available=True,
        transport="http",
        http_url=resolved_url,
        reason="http_reachable",
        flags=flags,
    )


def _skipped_operation(
    *,
    operation: str,
    reason: str,
    state: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    result = {
        "status": "skipped",
        "operation": operation,
        "reason": reason,
        "COORDINATOR_AVAILABLE": bool(state and state.get("COORDINATOR_AVAILABLE", False)),
        "COORDINATION_TRANSPORT": (
            state.get("COORDINATION_TRANSPORT", "none") if state else "none"
        ),
    }
    if extra:
        result.update(extra)
    return result


def _normalize_operation_response(
    *,
    operation: str,
    response: dict[str, Any],
    state: dict[str, Any],
) -> dict[str, Any]:
    status_code = response["status_code"]
    if status_code is None or status_code >= 500:
        return _skipped_operation(
            operation=operation,
            reason="coordinator_unreachable",
            state=state,
            extra={"error": response.get("error")},
        )
    if status_code == 404:
        return _skipped_operation(
            operation=operation,
            reason="capability_unavailable",
            state=state,
        )
    if status_code in (401, 403):
        # 401 and 403 mean different things and want different fixes: a
        # rejected credential versus a valid credential doing something it may
        # not. Collapsing both into "unauthorized" is why a 403 reading "API
        # key is not permitted to act as requested agent_id" reached operators
        # as "coordinator lock skipped (unauthorized)" and went undiagnosed for
        # days. Carry the server's own explanation through.
        detail = None
        data = response.get("data")
        if isinstance(data, dict):
            raw_detail = data.get("detail")
            if isinstance(raw_detail, str) and raw_detail:
                detail = raw_detail[:200]
        return _skipped_operation(
            operation=operation,
            reason="unauthorized" if status_code == 401 else "forbidden",
            state=state,
            extra={"status_code": status_code, **({"detail": detail} if detail else {})},
        )
    if 200 <= status_code < 300:
        payload = response.get("data")
        result: dict[str, Any] = {
            "status": "ok",
            "operation": operation,
            "COORDINATOR_AVAILABLE": True,
            "COORDINATION_TRANSPORT": state.get("COORDINATION_TRANSPORT", "http"),
            "status_code": status_code,
            "response": payload,
            "data": payload if isinstance(payload, dict) else {},
        }
        # Seeder/renderer compatibility: they historically read data.id /
        # data.issues rather than response.issue / response.issues.
        if isinstance(payload, dict):
            if isinstance(payload.get("issue"), dict):
                result["issue"] = payload["issue"]
                result["data"] = {**payload, **payload["issue"]}
            if isinstance(payload.get("issues"), list):
                result["issues"] = payload["issues"]
        return result
    return {
        "status": "error",
        "operation": operation,
        "COORDINATOR_AVAILABLE": True,
        "COORDINATION_TRANSPORT": state.get("COORDINATION_TRANSPORT", "http"),
        "status_code": status_code,
        "response": response.get("data"),
        "error": response.get("error"),
    }


def _execute_single_endpoint_operation(
    *,
    operation: str,
    capability_flag: str,
    method: str,
    path: str,
    payload: dict[str, Any] | None,
    http_url: str | None,
    api_key: str | None,
    _coordination_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    state = _coordination_state or detect_coordination(
        http_url=http_url, api_key=api_key
    )
    if not state["COORDINATOR_AVAILABLE"]:
        return _skipped_operation(
            operation=operation,
            reason="coordinator_unavailable",
            state=state,
        )
    if not state.get(capability_flag, False):
        return _skipped_operation(
            operation=operation,
            reason="capability_unavailable",
            state=state,
        )

    response = _http_request(
        method=method,
        path=path,
        payload=payload,
        http_url=state.get("http_url"),
        api_key=_resolve_api_key(api_key),
    )
    return _normalize_operation_response(
        operation=operation,
        response=response,
        state=state,
    )


def _execute_vendor_registry_operation(
    *,
    operation: str,
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Execute a registry route without pretending errors are empty success."""
    state = detect_coordination(http_url=http_url, api_key=api_key)
    if not state["COORDINATOR_AVAILABLE"]:
        return _skipped_operation(
            operation=operation,
            reason="coordinator_unavailable",
            state=state,
        )
    response = _http_request(
        method=method,
        path=path,
        payload=payload,
        http_url=state.get("http_url"),
        api_key=_resolve_api_key(api_key),
    )
    data = response.get("data")
    status_code = response.get("status_code")
    if isinstance(status_code, int) and status_code >= 500:
        return {
            "status": "error",
            "operation": operation,
            "reason": "server_error",
            "COORDINATOR_AVAILABLE": True,
            "COORDINATION_TRANSPORT": state.get("COORDINATION_TRANSPORT", "http"),
            "status_code": status_code,
            "response": data,
            "error": response.get("error"),
        }
    if isinstance(status_code, int) and 200 <= status_code < 300 and not isinstance(
        data, dict
    ):
        return {
            "status": "error",
            "operation": operation,
            "reason": "malformed_response",
            "COORDINATOR_AVAILABLE": True,
            "COORDINATION_TRANSPORT": state.get("COORDINATION_TRANSPORT", "http"),
            "status_code": status_code,
            "response": data,
            "error": "Coordinator returned a non-object registry payload",
        }
    if status_code == 404 and isinstance(data, dict):
        detail = data.get("detail")
        if detail == "unknown_vendor_lane":
            return {
                "status": "error",
                "operation": operation,
                "COORDINATOR_AVAILABLE": True,
                "COORDINATION_TRANSPORT": state.get("COORDINATION_TRANSPORT", "http"),
                "status_code": 404,
                "response": data,
                "error": detail,
            }
    return _normalize_operation_response(
        operation=operation,
        response=response,
        state=state,
    )


def try_list_vendors(
    *,
    capability: str | None = None,
    archetype: str | None = None,
    dispatch_mode: str | None = None,
    location: str | None = None,
    available_only: bool = False,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Return configured vendor lanes through the native operation envelope."""
    params: list[tuple[str, str]] = []
    for name, value in (
        ("capability", capability),
        ("archetype", archetype),
        ("dispatch_mode", dispatch_mode),
        ("location", location),
    ):
        if value is not None:
            params.append((name, value))
    if available_only:
        params.append(("available_only", "true"))
    query = url_parse.urlencode(params)
    path = f"/vendors?{query}" if query else "/vendors"
    return _execute_vendor_registry_operation(
        operation="list_vendors",
        method="GET",
        path=path,
        http_url=http_url,
        api_key=api_key,
    )


def try_get_vendor_availability(
    agent_id: str,
    *,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Return one exact lane's availability without provider-name inference."""
    quoted_agent_id = url_parse.quote(agent_id, safe="")
    return _execute_vendor_registry_operation(
        operation="get_vendor_availability",
        method="GET",
        path=f"/vendors/{quoted_agent_id}/availability",
        http_url=http_url,
        api_key=api_key,
    )


def try_report_vendor_rate_limit(
    agent_id: str,
    observation: dict[str, Any],
    *,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Report a capacity observation for an exact configured lane."""
    quoted_agent_id = url_parse.quote(agent_id, safe="")
    return _execute_vendor_registry_operation(
        operation="report_vendor_rate_limit",
        method="POST",
        path=f"/vendors/{quoted_agent_id}/rate-limit-observations",
        payload=observation,
        http_url=http_url,
        api_key=api_key,
    )


def _execute_multi_endpoint_operation(
    *,
    operation: str,
    capability_flag: str,
    endpoints: list[tuple[str, str]],
    payload: dict[str, Any] | None,
    http_url: str | None,
    api_key: str | None,
) -> dict[str, Any]:
    state = detect_coordination(http_url=http_url, api_key=api_key)
    if not state["COORDINATOR_AVAILABLE"]:
        return _skipped_operation(
            operation=operation,
            reason="coordinator_unavailable",
            state=state,
        )
    if not state.get(capability_flag, False):
        return _skipped_operation(
            operation=operation,
            reason="capability_unavailable",
            state=state,
        )

    resolved_api_key = _resolve_api_key(api_key)
    saw_not_found = False
    for method, path in endpoints:
        response = _http_request(
            method=method,
            path=path,
            payload=payload if method.upper() != "GET" else None,
            http_url=state.get("http_url"),
            api_key=resolved_api_key,
        )
        status_code = response["status_code"]
        if status_code == 404:
            saw_not_found = True
            continue
        return _normalize_operation_response(
            operation=operation,
            response=response,
            state=state,
        )

    if saw_not_found:
        return _skipped_operation(
            operation=operation,
            reason="capability_unavailable",
            state=state,
        )
    return _skipped_operation(
        operation=operation,
        reason="coordinator_unreachable",
        state=state,
    )


#: The coordinator's exact wording when an API key is bound to one identity and
#: the request names another. Matching it keeps the retry below narrow: any
#: other 403 is a real authorization failure and must not be retried.
_IDENTITY_REFUSED = "not permitted to act as requested"


def _identity_was_refused(result: dict[str, Any]) -> bool:
    return result.get("reason") == "forbidden" and _IDENTITY_REFUSED in str(
        result.get("detail") or ""
    )


def _identity_request(
    *,
    operation: str,
    capability_flag: str,
    path: str,
    payload: dict[str, Any],
    identity: dict[str, Any],
    http_url: str | None,
    api_key: str | None,
) -> dict[str, Any]:
    """Send an identity-bearing request, retrying once without identity if refused.

    Two deployment shapes have to work, and the client cannot tell them apart:

    * a key listed in ``COORDINATION_API_KEY_IDENTITIES`` is *bound*, and
      ``resolve_identity`` 403s on any request naming a different identity. The
      caller cannot know the bound name, so it must send none.
    * a key in ``COORDINATION_API_KEYS`` with no identity entry is *unbound*,
      and the request's own identity is all the server has. Sending none there
      collapses every agent to the ``cloud-agent`` default: two agents could
      release each other's locks, and memory would lose its author.

    Blanking unconditionally fixes the first and breaks the second. So the
    caller's identity goes first, which is correct for an unbound key, and a
    refusal -- the one error that means "you are bound" -- triggers a single
    retry without it. Each deployment pays at most one extra round trip, and
    only when the server has said the first attempt was wrong.
    """
    attempt = _execute_single_endpoint_operation(
        operation=operation,
        capability_flag=capability_flag,
        method="POST",
        path=path,
        payload={**payload, **identity},
        http_url=http_url,
        api_key=api_key,
    )
    if not _identity_was_refused(attempt):
        return attempt
    blanked = dict.fromkeys(identity, "")
    return _execute_single_endpoint_operation(
        operation=operation,
        capability_flag=capability_flag,
        method="POST",
        path=path,
        payload={**payload, **blanked},
        http_url=http_url,
        api_key=api_key,
    )


def try_lock(
    *,
    file_path: str,
    agent_id: str,
    agent_type: str,
    session_id: str | None = None,
    reason: str | None = None,
    ttl_minutes: int = 30,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Acquire a coordinator lock when lock capability is available."""
    return _identity_request(
        operation="try_lock",
        capability_flag="CAN_LOCK",
        path="/locks/acquire",
        payload={
            "file_path": file_path,
            "session_id": session_id,
            "reason": reason,
            "ttl_minutes": ttl_minutes,
        },
        identity={"agent_id": agent_id, "agent_type": agent_type},
        http_url=http_url,
        api_key=api_key,
    )


def try_unlock(
    *,
    file_path: str,
    agent_id: str,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Release a coordinator lock when lock capability is available."""
    # Same binding rule as acquire: a release naming an identity the key is not
    # bound to is refused, stranding the lock until its TTL expires.
    return _identity_request(
        operation="try_unlock",
        capability_flag="CAN_LOCK",
        path="/locks/release",
        payload={"file_path": file_path},
        identity={"agent_id": agent_id},
        http_url=http_url,
        api_key=api_key,
    )


def try_submit_work(
    *,
    task_type: str,
    task_description: str,
    input_data: dict[str, Any] | None = None,
    priority: int = 5,
    depends_on: list[str] | None = None,
    projection_key: dict[str, Any] | None = None,
    projection_labels: list[str] | None = None,
    claim_immediately: bool = False,
    http_url: str | None = None,
    api_key: str | None = None,
    _coordination_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Submit queue work when queue capability is available."""
    validation_reason = _validate_projection_payload(projection_key, input_data, projection_labels)
    if validation_reason is not None:
        return {"status": "failed", "reason": validation_reason}
    return _execute_single_endpoint_operation(
        operation="try_submit_work",
        capability_flag="CAN_QUEUE_WORK",
        method="POST",
        path="/work/submit",
        payload={
            "task_type": task_type,
            "task_description": task_description,
            "input_data": input_data,
            "priority": priority,
            "depends_on": depends_on,
            **({"claim_immediately": True} if claim_immediately else {}),
            **({"projection_key": projection_key} if projection_key is not None else {}),
            **(
                {"projection_labels": projection_labels}
                if projection_labels is not None
                else {}
            ),
        },
        http_url=http_url,
        api_key=api_key,
        _coordination_state=_coordination_state,
    )


_PROJECTION_IDENTITY_FIELDS = frozenset({"change_id", "phase", "transition_sequence"})
_PROJECTION_PHASES = frozenset(
    {
        "INIT",
        "GATEKEEPER",
        "PLAN",
        "PLAN_ITERATE",
        "PLAN_REVIEW",
        "PLAN_FIX",
        "IMPLEMENT",
        "IMPL_ITERATE",
        "IMPL_REVIEW",
        "IMPL_FIX",
        "VALIDATE",
        "VAL_REVIEW",
        "VAL_FIX",
        "SUBMIT_PR",
        "ESCALATE",
        "DONE",
    }
)


def _validate_projection_payload(
    projection_key: dict[str, Any] | None,
    input_data: dict[str, Any] | None,
    projection_labels: list[str] | None = None,
) -> str | None:
    """Return a no-raise failure reason for invalid projection identity."""
    if projection_key is not None:
        if set(projection_key) != _PROJECTION_IDENTITY_FIELDS:
            return "invalid_projection_key"
        change_id = projection_key["change_id"]
        phase = projection_key["phase"]
        sequence = projection_key["transition_sequence"]
        if (
            not isinstance(change_id, str)
            or re.fullmatch(r"[a-z0-9][a-z0-9-]{0,127}", change_id) is None
        ):
            return "invalid_projection_key"
        if phase not in _PROJECTION_PHASES:
            return "invalid_projection_key"
        if (
            isinstance(sequence, bool)
            or not isinstance(sequence, int)
            or not 0 <= sequence <= 2147483647
        ):
            return "invalid_projection_key"
    if projection_labels is not None:
        if projection_key is None or projection_labels != [
            f"change:{projection_key['change_id']}",
            "projection:autopilot-phase",
        ]:
            return "invalid_projection_labels"
    duplicated = _PROJECTION_IDENTITY_FIELDS.intersection(input_data or {})
    if duplicated:
        return "reserved_projection_key"
    return None


def try_reconcile_work_projection(
    *,
    projection_key: dict[str, Any],
    projection_labels: list[str] | None = None,
    task_type: str,
    task_description: str,
    input_data: dict[str, Any] | None = None,
    priority: int = 5,
    agent_requirements: dict[str, Any] | None = None,
    http_url: str | None = None,
    api_key: str | None = None,
    _coordination_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Reconcile a queue projection without raising transport failures."""
    validation_reason = _validate_projection_payload(projection_key, input_data, projection_labels)
    if validation_reason is not None:
        return {"status": "failed", "reason": validation_reason}
    return _execute_single_endpoint_operation(
        operation="try_reconcile_work_projection",
        capability_flag="CAN_QUEUE_WORK",
        method="POST",
        path="/work/reconcile",
        payload={
            "projection_key": projection_key,
            **(
                {"projection_labels": projection_labels}
                if projection_labels is not None
                else {}
            ),
            "task_type": task_type,
            "task_description": task_description,
            "input_data": input_data,
            "priority": priority,
            "agent_requirements": agent_requirements,
        },
        http_url=http_url,
        api_key=api_key,
        _coordination_state=_coordination_state,
    )


def try_get_work(
    *,
    agent_id: str | None,
    agent_type: str | None,
    task_types: list[str] | None = None,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Claim queue work when queue capability is available."""
    return _execute_single_endpoint_operation(
        operation="try_get_work",
        capability_flag="CAN_QUEUE_WORK",
        method="POST",
        path="/work/claim",
        payload={
            **({"agent_id": agent_id} if agent_id is not None else {}),
            **({"agent_type": agent_type} if agent_type is not None else {}),
            "task_types": task_types,
        },
        http_url=http_url,
        api_key=api_key,
    )


def try_complete_work(
    *,
    task_id: str,
    agent_id: str | None,
    success: bool,
    result: dict[str, Any] | None = None,
    error_message: str | None = None,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Complete queue work when queue capability is available."""
    return _execute_single_endpoint_operation(
        operation="try_complete_work",
        capability_flag="CAN_QUEUE_WORK",
        method="POST",
        path="/work/complete",
        payload={
            "task_id": task_id,
            **({"agent_id": agent_id} if agent_id is not None else {}),
            "success": success,
            "result": result,
            "error_message": error_message,
        },
        http_url=http_url,
        api_key=api_key,
    )


def try_handoff_write(
    *,
    agent_id: str,
    agent_type: str | None = None,
    summary: str,
    session_id: str | None = None,
    content: dict[str, Any] | None = None,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Write handoff context when handoff capability is available."""
    structured = content or {}
    payload: dict[str, Any] = {
        "session_id": session_id,
        "summary": summary,
        "completed_work": structured.get("completed_work"),
        "in_progress": structured.get("in_progress"),
        "decisions": structured.get("decisions"),
        "next_steps": structured.get("next_steps"),
        "relevant_files": structured.get("relevant_files"),
    }
    if "supervisor_record" in structured:
        payload["supervisor_record"] = structured["supervisor_record"]
    # When the bridge authenticates via an API key, the server's
    # resolve_identity() uses the principal's bound identity and 403s
    # on a mismatched request agent_id. Omit the identity fields so
    # the server populates them from the principal. Only forward the
    # caller-provided identity on the truly unauthenticated path
    # (no api_key arg and no COORDINATION_API_KEY env var), where
    # resolve_identity legitimately falls back to the request fields.
    if _resolve_api_key(api_key) is None:
        payload["agent_id"] = agent_id
        payload["agent_type"] = agent_type
    return _execute_multi_endpoint_operation(
        operation="try_handoff_write",
        capability_flag="CAN_HANDOFF",
        endpoints=_HANDOFF_WRITE_ENDPOINTS,
        payload=payload,
        http_url=http_url,
        api_key=api_key,
    )


def try_handoff_read(
    *,
    agent_id: str | None = None,
    session_id: str | None = None,
    limit: int = 1,
    supervisor_only: bool = False,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Read handoff context when handoff capability is available."""
    return _execute_multi_endpoint_operation(
        operation="try_handoff_read",
        capability_flag="CAN_HANDOFF",
        endpoints=_HANDOFF_READ_ENDPOINTS,
        payload={
            "agent_id": agent_id,
            "session_id": session_id,
            "limit": limit,
            "supervisor_only": supervisor_only,
        },
        http_url=http_url,
        api_key=api_key,
    )


def try_remember(
    *,
    agent_id: str,
    event_type: str,
    summary: str,
    session_id: str | None = None,
    details: dict[str, Any] | None = None,
    outcome: str | None = None,
    lessons: list[str] | None = None,
    tags: list[str] | None = None,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Store coordinator memory when memory capability is available."""
    # A bound key refuses any other agent_id; before this retry that silently
    # dropped every approval-gate audit record, whose sink writes as
    # "approval-gate" (the logical actor still travels in ``details``).
    return _identity_request(
        operation="try_remember",
        capability_flag="CAN_MEMORY",
        path="/memory/store",
        identity={"agent_id": agent_id},
        payload={
            "session_id": session_id,
            "event_type": event_type,
            "summary": summary,
            "details": details,
            "outcome": outcome,
            "lessons": lessons,
            "tags": tags,
        },
        http_url=http_url,
        api_key=api_key,
    )


def try_recall(
    *,
    agent_id: str,
    tags: list[str] | None = None,
    event_type: str | None = None,
    limit: int = 10,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Query coordinator memory when memory capability is available.

    On a key bound to an identity other than ``agent_id``, the retry recalls
    the *bound* identity's memories, not ``agent_id``'s: the server resolves
    the blanked identity to the key's principal, so the result is never
    unscoped and never another agent's, but callers must not assume it is
    scoped to the ``agent_id`` they passed.
    """
    return _identity_request(
        operation="try_recall",
        capability_flag="CAN_MEMORY",
        path="/memory/query",
        identity={"agent_id": agent_id},
        payload={
            "tags": tags,
            "event_type": event_type,
            "limit": limit,
        },
        http_url=http_url,
        api_key=api_key,
    )


def try_check_guardrails(
    *,
    operation_text: str,
    file_paths: list[str] | None = None,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Run a guardrail pre-check when guardrail capability is available."""
    return _execute_single_endpoint_operation(
        operation="try_check_guardrails",
        capability_flag="CAN_GUARDRAILS",
        method="POST",
        path="/guardrails/check",
        payload={
            "operation_text": operation_text,
            "file_paths": file_paths,
        },
        http_url=http_url,
        api_key=api_key,
    )


def _execute_feature_operation(
    *,
    operation: str,
    operation_id: str,
    payload: dict[str, Any] | None = None,
    path_values: dict[str, str] | None = None,
    http_url: str | None,
    api_key: str | None,
) -> dict[str, Any]:
    """Run a feature-registry operation whose method and path come from the contract."""
    op = _FEATURE_OPERATIONS[operation_id]
    path = op.path
    for name in op.path_params:
        path = path.replace("{" + name + "}", url_parse.quote((path_values or {})[name], safe=""))
    return _execute_single_endpoint_operation(
        operation=operation,
        capability_flag="CAN_FEATURE_REGISTRY",
        method=op.method,
        path=path,
        payload=payload,
        http_url=http_url,
        api_key=api_key,
    )


def try_register_feature(
    *,
    feature_id: str,
    resource_claims: list[str],
    title: str | None = None,
    agent_id: str | None = None,
    branch_name: str | None = None,
    merge_priority: int = 5,
    metadata: dict[str, Any] | None = None,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Register a feature with resource claims via HTTP.

    On ``ok``, ``data`` is a ``FeatureRegisterResult``.
    """
    payload: FeatureRegisterRequest = {
        "feature_id": feature_id,
        "resource_claims": resource_claims,
        "title": title,
        "agent_id": agent_id,
        "branch_name": branch_name,
        "merge_priority": merge_priority,
        "metadata": metadata,
    }
    return _execute_feature_operation(
        operation="try_register_feature",
        operation_id="registerFeature",
        payload=dict(payload),
        http_url=http_url,
        api_key=api_key,
    )


def try_deregister_feature(
    *,
    feature_id: str,
    status: str = "completed",
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Deregister a feature (mark completed/cancelled) via HTTP.

    On ``ok``, ``data`` is a ``FeatureDeregisterResult``.
    """
    payload: FeatureDeregisterRequest = {
        "feature_id": feature_id,
        "status": status,  # type: ignore[typeddict-item]  # validated server-side
    }
    return _execute_feature_operation(
        operation="try_deregister_feature",
        operation_id="deregisterFeature",
        payload=dict(payload),
        http_url=http_url,
        api_key=api_key,
    )


def try_get_feature(
    *,
    feature_id: str,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Get one feature's details via HTTP.

    On ``ok``, ``data`` is a ``FeatureDetail``. An unknown ``feature_id`` (404)
    returns a non-``ok`` envelope; it never raises.
    """
    return _execute_feature_operation(
        operation="try_get_feature",
        operation_id="getFeature",
        path_values={"feature_id": feature_id},
        http_url=http_url,
        api_key=api_key,
    )


def try_list_active_features(
    *,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """List active features by merge priority via HTTP.

    On ``ok``, ``data`` is an ``ActiveFeaturesEnvelope`` (``features``, ``count``,
    ``truncated``).
    """
    return _execute_feature_operation(
        operation="try_list_active_features",
        operation_id="listActiveFeatures",
        http_url=http_url,
        api_key=api_key,
    )


def try_analyze_feature_conflicts(
    *,
    candidate_feature_id: str,
    candidate_claims: list[str],
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Analyze a candidate's resource conflicts against active features via HTTP.

    On ``ok``, ``data`` is a ``ConflictReport``.
    """
    payload: FeatureConflictsRequest = {
        "candidate_feature_id": candidate_feature_id,
        "candidate_claims": candidate_claims,
    }
    return _execute_feature_operation(
        operation="try_analyze_feature_conflicts",
        operation_id="analyzeFeatureConflicts",
        payload=dict(payload),
        http_url=http_url,
        api_key=api_key,
    )


def try_enqueue_merge(
    *,
    feature_id: str,
    pr_url: str | None = None,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Enqueue a feature for merge ordering via HTTP."""
    return _execute_single_endpoint_operation(
        operation="try_enqueue_merge",
        capability_flag="CAN_MERGE_QUEUE",
        method="POST",
        path="/merge-queue/enqueue",
        payload={
            "feature_id": feature_id,
            "pr_url": pr_url,
        },
        http_url=http_url,
        api_key=api_key,
    )


def try_pre_merge_checks(
    *,
    feature_id: str,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Run pre-merge validation checks via HTTP."""
    return _execute_single_endpoint_operation(
        operation="try_pre_merge_checks",
        capability_flag="CAN_MERGE_QUEUE",
        method="POST",
        path=f"/merge-queue/check/{feature_id}",
        payload=None,
        http_url=http_url,
        api_key=api_key,
    )


def try_mark_merged(
    *,
    feature_id: str,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Mark a feature as merged and deregister via HTTP."""
    return _execute_single_endpoint_operation(
        operation="try_mark_merged",
        capability_flag="CAN_MERGE_QUEUE",
        method="POST",
        path=f"/merge-queue/merged/{feature_id}",
        payload=None,
        http_url=http_url,
        api_key=api_key,
    )


def try_send_message(
    *,
    body: str,
    to: list[str] | None = None,
    reply_to: str | None = None,
    session_id: str | None = None,
    request_id: str | None = None,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Post a board message as an agent; never sends a board key.

    ``request_id`` makes a retried post store one message; pass the same value
    on a retry. When omitted a fresh one is generated.
    """
    payload: dict[str, Any] = {
        "body": body,
        "request_id": request_id or uuid.uuid4().hex,
    }
    if to is not None:
        payload["to"] = to
    if reply_to is not None:
        payload["reply_to"] = reply_to
    if session_id is not None:
        payload["session_id"] = session_id
    return _execute_single_endpoint_operation(
        operation="try_send_message",
        capability_flag="CAN_MESSAGE",
        method="POST",
        path="/messages",
        payload=payload,
        http_url=http_url,
        api_key=api_key,
    )


def try_check_inbox(
    *,
    session_id: str,
    limit: int = 20,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Read a session's queued messages, then confirm delivery of exactly those ids."""
    state = detect_coordination(http_url=http_url, api_key=api_key)
    query = url_parse.urlencode({"session_id": session_id, "limit": limit})
    inbox = _execute_single_endpoint_operation(
        operation="try_check_inbox",
        capability_flag="CAN_MESSAGE",
        method="GET",
        path=f"/messages/inbox?{query}",
        payload=None,
        http_url=http_url,
        api_key=api_key,
        _coordination_state=state,
    )
    if inbox.get("status") != "ok":
        return inbox
    deliveries = inbox["data"].get("deliveries")
    ids = [
        item["message_id"]
        for item in (deliveries if isinstance(deliveries, list) else [])
        if isinstance(item, dict) and isinstance(item.get("message_id"), str)
    ]
    if not ids:
        return inbox
    receipt = _execute_single_endpoint_operation(
        operation="try_check_inbox",
        capability_flag="CAN_MESSAGE",
        method="POST",
        path="/messages/delivered",
        payload={"session_id": session_id, "message_ids": ids},
        http_url=http_url,
        api_key=api_key,
        _coordination_state=state,
    )
    # A failed receipt leaves the deliveries queued, so they are returned again:
    # delivery is at-least-once, and the caller still has the messages.
    return {**inbox, "receipt": receipt["status"]}


def try_ack_message(
    *,
    message_id: str,
    session_id: str,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Acknowledge a delivered message on behalf of a session."""
    return _execute_single_endpoint_operation(
        operation="try_ack_message",
        capability_flag="CAN_MESSAGE",
        method="POST",
        path=f"/messages/{url_parse.quote(message_id, safe='')}/ack",
        payload={"session_id": session_id},
        http_url=http_url,
        api_key=api_key,
    )


def _github_issue_dispatch(operation: str, **kwargs: Any) -> dict[str, Any] | None:
    """Return a GitHub-backed result, or None to use the coordinator."""
    try:
        import github_issues
    except ImportError:
        return None
    if github_issues.issues_backend() != "github":
        return None
    try:
        client = github_issues._default_client()
    except RuntimeError:
        return github_issues._unconfigured(operation)
    method = getattr(
        client,
        {
            "try_issue_create": "create",
            "try_issue_list": "list_issues",
            "try_issue_show": "show",
            "try_issue_update": "update",
            "try_issue_close": "close",
            "try_issue_comment": "comment",
            "try_issue_ready": "ready",
            "try_issue_blocked": "blocked",
            "try_issue_search": "search",
        }[operation],
    )
    return method(**kwargs)


def try_issue_create(
    *,
    title: str,
    description: str | None = None,
    issue_type: str = "task",
    priority: int = 5,
    labels: list[str] | None = None,
    parent_id: str | None = None,
    assignee: str | None = None,
    depends_on: list[str] | None = None,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Create a new issue via GitHub (preferred) or the coordinator HTTP API."""
    github = _github_issue_dispatch(
        "try_issue_create",
        title=title,
        description=description,
        issue_type=issue_type,
        priority=priority,
        labels=labels,
        parent_id=parent_id,
        assignee=assignee,
        depends_on=depends_on,
    )
    if github is not None:
        return github
    payload: dict[str, Any] = {
        "title": title,
        "description": description,
        "issue_type": issue_type,
        "priority": priority,
    }
    if labels is not None:
        payload["labels"] = labels
    if parent_id is not None:
        payload["parent_id"] = parent_id
    if assignee is not None:
        payload["assignee"] = assignee
    if depends_on is not None:
        payload["depends_on"] = depends_on
    return _execute_single_endpoint_operation(
        operation="try_issue_create",
        capability_flag="CAN_ISSUES",
        method="POST",
        path="/issues/create",
        payload=payload,
        http_url=http_url,
        api_key=api_key,
    )


def try_issue_list(
    *,
    status: str | None = None,
    issue_type: str | None = None,
    labels: list[str] | None = None,
    parent_id: str | None = None,
    assignee: str | None = None,
    limit: int | None = None,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """List issues with optional filters via GitHub or the coordinator HTTP API."""
    github = _github_issue_dispatch(
        "try_issue_list",
        status=status,
        issue_type=issue_type,
        labels=labels,
        parent_id=parent_id,
        assignee=assignee,
        limit=limit,
    )
    if github is not None:
        return github
    payload: dict[str, Any] = {}
    if status is not None:
        payload["status"] = status
    if issue_type is not None:
        payload["issue_type"] = issue_type
    if labels is not None:
        payload["labels"] = labels
    if parent_id is not None:
        payload["parent_id"] = parent_id
    if assignee is not None:
        payload["assignee"] = assignee
    if limit is not None:
        payload["limit"] = limit
    return _execute_single_endpoint_operation(
        operation="try_issue_list",
        capability_flag="CAN_ISSUES",
        method="POST",
        path="/issues/list",
        payload=payload,
        http_url=http_url,
        api_key=api_key,
    )


def _require_projection_operation_success(
    result: dict[str, Any], *, default_reason: str
) -> dict[str, Any]:
    """Treat HTTP-200 issue-service rejections as projection failures."""
    if result.get("status") != "ok":
        return result
    response = result.get("response")
    if isinstance(response, dict) and response.get("success") is True:
        return result
    reason = response.get("reason") if isinstance(response, dict) else None
    return {
        **result,
        "status": "failed",
        "reason": str(reason or default_reason)[:200],
    }


def try_projection_issue_list(
    *,
    labels: list[str],
    limit: int = 100,
    http_url: str,
    api_key: str | None = None,
    _coordination_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """List projection-owned issue rows via the coordinator only."""
    result = _execute_single_endpoint_operation(
        operation="try_projection_issue_list",
        capability_flag="CAN_ISSUES",
        method="POST",
        path="/issues/list",
        payload={"labels": labels, "limit": min(max(limit, 1), 100)},
        http_url=http_url,
        api_key=api_key,
        _coordination_state=_coordination_state,
    )
    return _require_projection_operation_success(
        result, default_reason="issue_list_rejected"
    )


def try_issue_show(
    *,
    issue_id: str,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Fetch a single issue's full details via GitHub or the coordinator HTTP API."""
    github = _github_issue_dispatch("try_issue_show", issue_id=issue_id)
    if github is not None:
        return github
    return _execute_single_endpoint_operation(
        operation="try_issue_show",
        capability_flag="CAN_ISSUES",
        method="GET",
        path=f"/issues/{issue_id}",
        payload=None,
        http_url=http_url,
        api_key=api_key,
    )


def try_issue_update(
    *,
    issue_id: str,
    title: str | None = None,
    description: str | None = None,
    status: str | None = None,
    priority: int | None = None,
    labels: list[str] | None = None,
    assignee: str | None = None,
    issue_type: str | None = None,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Update an issue via GitHub or the coordinator HTTP API."""
    github = _github_issue_dispatch(
        "try_issue_update",
        issue_id=issue_id,
        title=title,
        description=description,
        status=status,
        priority=priority,
        labels=labels,
        assignee=assignee,
        issue_type=issue_type,
    )
    if github is not None:
        return github
    payload: dict[str, Any] = {"issue_id": issue_id}
    if title is not None:
        payload["title"] = title
    if description is not None:
        payload["description"] = description
    if status is not None:
        payload["status"] = status
    if priority is not None:
        payload["priority"] = priority
    if labels is not None:
        payload["labels"] = labels
    if assignee is not None:
        payload["assignee"] = assignee
    if issue_type is not None:
        payload["issue_type"] = issue_type
    return _execute_single_endpoint_operation(
        operation="try_issue_update",
        capability_flag="CAN_ISSUES",
        method="POST",
        path="/issues/update",
        payload=payload,
        http_url=http_url,
        api_key=api_key,
    )


def try_projection_issue_update(
    *,
    issue_id: str,
    labels: list[str],
    http_url: str,
    api_key: str | None = None,
    _coordination_state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Replace adapter-owned projection labels via the coordinator only."""
    result = _execute_single_endpoint_operation(
        operation="try_projection_issue_update",
        capability_flag="CAN_ISSUES",
        method="POST",
        path="/issues/update",
        payload={"issue_id": issue_id, "labels": labels},
        http_url=http_url,
        api_key=api_key,
        _coordination_state=_coordination_state,
    )
    return _require_projection_operation_success(
        result, default_reason="issue_update_rejected"
    )


def try_issue_close(
    *,
    issue_id: str | None = None,
    issue_ids: list[str] | None = None,
    reason: str | None = None,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Close one or more issues via the coordinator HTTP API.

    Exactly one of ``issue_id`` (single) or ``issue_ids`` (batch) must be set.
    """
    github = _github_issue_dispatch(
        "try_issue_close",
        issue_id=issue_id,
        issue_ids=issue_ids,
        reason=reason,
    )
    if github is not None:
        return github
    payload: dict[str, Any] = {}
    if issue_id is not None:
        payload["issue_id"] = issue_id
    if issue_ids is not None:
        payload["issue_ids"] = issue_ids
    if reason is not None:
        payload["reason"] = reason
    return _execute_single_endpoint_operation(
        operation="try_issue_close",
        capability_flag="CAN_ISSUES",
        method="POST",
        path="/issues/close",
        payload=payload,
        http_url=http_url,
        api_key=api_key,
    )


def try_issue_comment(
    *,
    issue_id: str,
    body: str,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Append a comment to an issue via GitHub or the coordinator HTTP API."""
    github = _github_issue_dispatch("try_issue_comment", issue_id=issue_id, body=body)
    if github is not None:
        return github
    return _execute_single_endpoint_operation(
        operation="try_issue_comment",
        capability_flag="CAN_ISSUES",
        method="POST",
        path="/issues/comment",
        payload={"issue_id": issue_id, "body": body},
        http_url=http_url,
        api_key=api_key,
    )


def try_issue_ready(
    *,
    parent_id: str | None = None,
    limit: int | None = None,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """List issues with no unresolved dependencies via GitHub or the coordinator."""
    github = _github_issue_dispatch("try_issue_ready", parent_id=parent_id, limit=limit)
    if github is not None:
        return github
    payload: dict[str, Any] = {}
    if parent_id is not None:
        payload["parent_id"] = parent_id
    if limit is not None:
        payload["limit"] = limit
    return _execute_single_endpoint_operation(
        operation="try_issue_ready",
        capability_flag="CAN_ISSUES",
        method="POST",
        path="/issues/ready",
        payload=payload,
        http_url=http_url,
        api_key=api_key,
    )


def try_issue_blocked(
    *,
    limit: int | None = None,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """List issues blocked by unresolved dependencies via the coordinator HTTP API.

    This endpoint is a GET that accepts ``limit`` as a query parameter.
    """
    github = _github_issue_dispatch("try_issue_blocked", limit=limit)
    if github is not None:
        return github
    path = "/issues/blocked"
    if limit is not None:
        path = f"{path}?limit={int(limit)}"
    return _execute_single_endpoint_operation(
        operation="try_issue_blocked",
        capability_flag="CAN_ISSUES",
        method="GET",
        path=path,
        payload=None,
        http_url=http_url,
        api_key=api_key,
    )


def try_issue_search(
    *,
    query: str,
    limit: int | None = None,
    http_url: str | None = None,
    api_key: str | None = None,
) -> dict[str, Any]:
    """Search issues by text matching via GitHub or the coordinator HTTP API."""
    github = _github_issue_dispatch("try_issue_search", query=query, limit=limit)
    if github is not None:
        return github
    payload: dict[str, Any] = {"query": query}
    if limit is not None:
        payload["limit"] = limit
    return _execute_single_endpoint_operation(
        operation="try_issue_search",
        capability_flag="CAN_ISSUES",
        method="POST",
        path="/issues/search",
        payload=payload,
        http_url=http_url,
        api_key=api_key,
    )


def _code_search_fallback(*, trigger: str, reason: str, state: str | None) -> dict[str, Any]:
    """Build the ri-12 D8 fallback record shared by every non-injectable result."""
    return {
        "trigger": trigger,
        "reason": reason,
        "strategy": "exact_search",
        "state": state,
    }


def classify_code_search_state(state: Any) -> dict[str, Any] | None:
    """Map a ``CodeSearchState`` wire value onto a fallback record.

    Returns ``None`` -- and only for the exact string ``"ready"`` -- to mean
    "these results may be injected". Every other value, including a state a
    later coordinator version introduces, a differently-cased spelling, or a
    non-string, yields a fallback record with trigger ``unavailable`` and
    reason ``unknown_state``.

    The mapping is therefore total over ``CodeSearchState`` by construction
    (ri-12 design D8): there is no input for which this function returns
    ``None`` without having recognized the ready state. Never raises.
    """
    if state == _CODE_SEARCH_READY_STATE:
        return None
    key = state if isinstance(state, str) else ""
    trigger, reason = _CODE_SEARCH_STATE_FALLBACKS.get(key, _CODE_SEARCH_UNKNOWN_STATE_FALLBACK)
    return _code_search_fallback(
        trigger=trigger,
        reason=reason,
        state=state if isinstance(state, str) else None,
    )


def _code_search_transport_fallback(reason: str) -> dict[str, Any]:
    """Fallback record for an outcome that never produced a response state."""
    return _code_search_fallback(
        trigger="unavailable",
        reason=_CODE_SEARCH_REASON_FALLBACKS.get(reason, _CODE_SEARCH_DEFAULT_FALLBACK_REASON),
        state=None,
    )


def _skipped_code_search(*, reason: str, state: dict[str, Any]) -> dict[str, Any]:
    return _skipped_operation(
        operation="try_code_search",
        reason=reason,
        state=state,
        extra={
            "status_code": None,
            "response": None,
            "code_search_state": None,
            "fallback": _code_search_transport_fallback(reason),
        },
    )


def _failed_code_search(
    *,
    reason: str,
    state: dict[str, Any],
    response: dict[str, Any],
) -> dict[str, Any]:
    return {
        "status": "failed",
        "operation": "try_code_search",
        "reason": reason,
        "COORDINATOR_AVAILABLE": bool(state.get("COORDINATOR_AVAILABLE", False)),
        "COORDINATION_TRANSPORT": state.get("COORDINATION_TRANSPORT", "none"),
        "status_code": response.get("status_code"),
        "response": response.get("data"),
        "code_search_state": None,
        "error": response.get("error"),
        "fallback": _code_search_transport_fallback(reason),
    }


def _code_search_ready_is_consistent(data: dict[str, Any]) -> bool:
    """Check the ready-state invariants ri-03's own model validator enforces.

    ``CodeSearchResponse`` cannot be constructed with ``state="ready"`` unless
    it is current, carries a result list, and requires no fallback
    (``code_search.py`` ``validate_state_invariants``). A body that claims
    ``ready`` without them did not come from that contract, so it is treated as
    malformed rather than injected on trust.
    """
    if data.get("current") is not True:
        return False
    if not isinstance(data.get("results"), list):
        return False
    fallback = data.get("fallback")
    return isinstance(fallback, dict) and fallback.get("required") is False


def try_code_search(
    *,
    query: str,
    repo_slug: str,
    source_revision: str,
    namespace: dict[str, Any],
    scope: dict[str, Any],
    index_id: str | None = None,
    limit: int = 10,
    offset: int = 0,
    languages: list[str] | None = None,
    paths: list[str] | None = None,
    http_url: str | None = None,
    api_key: str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Run a semantic code-search query over HTTP when the capability is present.

    This is the only place in ``skills/`` that speaks HTTP to ``/search/code``.
    It is a transport helper: it builds no scope, re-ranks nothing, and returns
    the coordinator's discriminated response untouched under ``"response"``.
    Retrieval policy (scope derivation, dedup, budgeting) belongs to
    ``context-engineering`` -- ri-12 design D1.

    Envelope, per the coordination-bridge *Uniform HTTP Helper Envelope*
    contract -- this function never raises:

    - ``status="skipped"`` with ``reason`` ``coordinator_unavailable`` or
      ``capability_absent`` when detection says the query cannot be made. No
      HTTP request is issued. Because ``CAN_CODE_SEARCH`` is deliberately
      absent from MCP tool probes (ri-03 scenario ``code-search.13``), an
      MCP-only transport always lands here -- injection is HTTP-only (D13).
    - ``status="failed"`` with a ``reason`` distinguishing an unreachable host
      (``coordinator_unreachable``), a rejected credential (``unauthorized``),
      a refused scope (``forbidden``), an unmounted or disabled route
      (``route_unavailable``), a rejected request body (``invalid_request``),
      an overload signal (``service_overloaded``), a server error
      (``service_error``), any other non-2xx (``unexpected_status``), and a
      body that is not a ``CodeSearchResponse`` (``malformed_response``).
    - ``status="ok"`` with the response under ``"response"`` and its state
      under ``"code_search_state"``.

    In every case the result carries a ``"fallback"`` key. It is ``None`` if
    and only if the coordinator returned a self-consistent ``ready`` response;
    otherwise it is the D8 fallback record ``{trigger, reason, strategy,
    state}``. Callers decide "may I inject?" by testing ``fallback is None``,
    which no unrecognized state can satisfy.

    Spec: openspec/changes/inject-scoped-semantic-context-into-coding-jobs/
          specs/coordination-bridge/spec.md -- Semantic Code Search Bridge
          Helper.
    """
    state = detect_coordination(http_url=http_url, api_key=api_key)
    if not state["COORDINATOR_AVAILABLE"]:
        return _skipped_code_search(reason="coordinator_unavailable", state=state)
    if not state.get("CAN_CODE_SEARCH", False):
        return _skipped_code_search(reason="capability_absent", state=state)

    payload: dict[str, Any] = {
        "query": query,
        "repo_slug": repo_slug,
        "source_revision": source_revision,
        "namespace": namespace,
        "scope": scope,
        "limit": limit,
        "offset": offset,
    }
    if index_id is not None:
        payload["index_id"] = index_id
    if languages is not None:
        payload["languages"] = languages
    if paths is not None:
        payload["paths"] = paths

    response = _http_request(
        method="POST",
        path=CODE_SEARCH_PATH,
        payload=payload,
        http_url=state.get("http_url"),
        api_key=_resolve_api_key(api_key),
        timeout=timeout,
    )

    status_code = response.get("status_code")
    if status_code is None:
        return _failed_code_search(reason="coordinator_unreachable", state=state, response=response)
    if not 200 <= status_code < 300:
        reason = _CODE_SEARCH_STATUS_REASONS.get(status_code)
        if reason is None:
            reason = "service_error" if status_code >= 500 else "unexpected_status"
        return _failed_code_search(reason=reason, state=state, response=response)

    data = response.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("state"), str):
        return _failed_code_search(reason="malformed_response", state=state, response=response)

    wire_state: str = data["state"]
    if wire_state == _CODE_SEARCH_READY_STATE and not _code_search_ready_is_consistent(data):
        return _failed_code_search(reason="malformed_response", state=state, response=response)

    return {
        "status": "ok",
        "operation": "try_code_search",
        "COORDINATOR_AVAILABLE": True,
        "COORDINATION_TRANSPORT": state.get("COORDINATION_TRANSPORT", "http"),
        "status_code": status_code,
        "response": data,
        "code_search_state": wire_state,
        "fallback": classify_code_search_state(wire_state),
    }


_ARCHETYPE_RESOLVE_REQUIRED_FIELDS = ("model", "system_prompt", "archetype", "reasons")


def try_resolve_archetype_for_phase(
    phase: str,
    signals: dict[str, Any] | None = None,
    *,
    provider: str | None = None,
    http_url: str | None = None,
    api_key: str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any] | None:
    """Resolve archetype, model, and system_prompt for an autopilot phase.

    Returns the response body dict ``{model, system_prompt, archetype, reasons}``
    on HTTP 200, or ``None`` on any failure (missing URL, network error,
    timeout, non-200 status, malformed response). Failures emit a structured
    WARNING via the module logger and never raise.

    Only the four keys above are required. Any further key the coordinator
    sends (``provider``, ``write_capable``, ``thinking``, ``procedure_mode``)
    is passed through unchanged. ``procedure_mode`` (OpenSpec add-skill-audit,
    D3) is optional: an older coordinator omits it and callers treat the mode
    as ``guided``. The bridge never injects the mode sentence itself; the
    coordinator has already appended it to ``system_prompt`` when the mode is
    not ``guided``, so forwarding ``system_prompt`` as-is is sufficient.

    Spec: openspec/changes/add-per-phase-archetype-resolution/specs/
          agent-coordinator/spec.md -- Phase Archetype Resolution Bridge Helper.
          openspec/changes/add-skill-audit/specs/agent-archetypes/spec.md --
          Procedure Mode Prompt Injection ("Bridge tolerates an older coordinator").
    Design decisions: D4 (bridge helper), D9 (failure mode); add-skill-audit D3.
    """
    resolved_url = _resolve_http_url(http_url)
    if not resolved_url:
        logger.warning(
            "try_resolve_archetype_for_phase failed for phase=%s provider=%s: "
            "missing_http_url; set COORDINATION_API_URL, provider model mapping, "
            "or AUTOPILOT_PHASE_MODEL_OVERRIDE to mitigate",
            phase,
            provider or "(default)",
        )
        return None

    resolved_key = _resolve_api_key(api_key)
    payload: dict[str, Any] = {"phase": phase, "signals": signals or {}}
    if provider:
        payload["provider"] = provider
    response = _http_request(
        method="POST",
        path="/archetypes/resolve_for_phase",
        payload=payload,
        http_url=resolved_url,
        api_key=resolved_key,
        timeout=timeout,
    )
    status = response.get("status_code")
    if status != 200:
        logger.warning(
            "try_resolve_archetype_for_phase failed for phase=%s provider=%s: "
            "HTTP status=%s error=%s; phase will dispatch with harness defaults; "
            "check provider model mapping or set AUTOPILOT_PHASE_MODEL_OVERRIDE "
            "to force a specific model",
            phase,
            provider or "(default)",
            status,
            response.get("error"),
        )
        return None

    data = response.get("data")
    if not isinstance(data, dict):
        logger.warning(
            "try_resolve_archetype_for_phase failed for phase=%s provider=%s: malformed_response "
            "(expected dict, got %s)",
            phase,
            provider or "(default)",
            type(data).__name__,
        )
        return None

    if not all(k in data for k in _ARCHETYPE_RESOLVE_REQUIRED_FIELDS):
        logger.warning(
            "try_resolve_archetype_for_phase failed for phase=%s provider=%s: malformed_response "
            "(missing required fields; got keys=%s)",
            phase,
            provider or "(default)",
            sorted(data.keys()),
        )
        return None

    return data


_SELECT_MODEL_REQUIRED_FIELDS = ("decision_id", "selected", "fallback")


def try_select_model_for_task(
    task_signals: dict[str, Any],
    *,
    routing_profile: dict[str, Any] | None = None,
    objective_profile: str | None = None,
    weight_overrides: dict[str, Any] | None = None,
    allow_exploration: bool = True,
    static_provider: str | None = None,
    static_model: str | None = None,
    http_url: str | None = None,
    api_key: str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    repo_root: Any = None,
) -> dict[str, Any] | None:
    """Select a model/lane for a task, falling back to a local static route.

    Tries ``POST /routing/select_model`` first. Local fallback triggers ONLY
    when the coordinator is genuinely unreachable -- missing/disallowed URL,
    network error, or timeout, all of which ``_http_request`` reports as
    ``status_code=None`` -- or when it returns a 200 with a malformed body. A
    concrete HTTP error the coordinator actually returned (422 for an invalid
    typed profile, 503 "no feasible candidate", etc.) is its real,
    authoritative answer: routing locally after one would silently mask a
    caller error or contradict a semantic "no candidate" verdict with a
    fabricated local one, defeating the point of the typed validation
    boundary. Design D8 restricts fallback to "transport timeout/
    unreachability" for exactly this reason (Codex review on PR #605). This
    helper never surfaces the coordinator's error body -- callers that need
    it should call the HTTP API directly.

    Local fallback also requires the caller to have supplied its own
    already-resolved ``static_provider``/``static_model``. Returns the
    coordinator's response dict on success; the local
    ``routing_fallback.local_static_route`` result (``source="local-static"``,
    ``fallback=True``) only when unreachable; and ``None`` otherwise -- no
    static provider/model, a concrete coordinator answer, or no exact local
    lane -- the same "no signal, use harness defaults" contract as
    ``try_resolve_archetype_for_phase``. Never raises.

    Spec: openspec/changes/implement-the-task-router-vendor-x-location-x-model/
          specs/task-routing/spec.md -- Requirement: Honest local fallback.
    Design decisions: D6 (additive assignment/provenance), D8 (local fallback).
    """
    payload: dict[str, Any] = {"task_signals": task_signals}
    if routing_profile is not None:
        payload["routing_profile"] = routing_profile
    if objective_profile is not None:
        payload["objective_profile"] = objective_profile
    if weight_overrides is not None:
        payload["weight_overrides"] = weight_overrides
    payload["allow_exploration"] = allow_exploration

    resolved_url = _resolve_http_url(http_url)
    if not resolved_url:
        logger.warning(
            "try_select_model_for_task failed: missing_http_url; falling back "
            "to local-static routing when a static provider/model was supplied"
        )
    else:
        response = _http_request(
            method="POST",
            path="/routing/select_model",
            payload=payload,
            http_url=resolved_url,
            api_key=_resolve_api_key(api_key),
            timeout=timeout,
        )
        status = response.get("status_code")
        data = response.get("data")
        if status == 200 and isinstance(data, dict) and all(
            k in data for k in _SELECT_MODEL_REQUIRED_FIELDS
        ):
            return data
        if status is not None and status != 200:
            # The coordinator is reachable and gave a concrete, authoritative
            # answer -- even an error -- never second-guess it with a locally
            # fabricated assignment.
            logger.warning(
                "try_select_model_for_task coordinator returned HTTP status=%s "
                "error=%s; treating as authoritative, not falling back to "
                "local-static routing",
                status,
                response.get("error"),
            )
            return None
        if status == 200:
            # 200 with a malformed body is not an authoritative answer -- it's
            # a broken response, so it degrades the same as unreachability.
            logger.warning(
                "try_select_model_for_task coordinator returned a malformed "
                "200 response: %r; falling back to local-static routing when "
                "a static provider/model was supplied",
                data,
            )
        else:
            logger.warning(
                "try_select_model_for_task coordinator unreachable: error=%s; "
                "falling back to local-static routing when a static "
                "provider/model was supplied",
                response.get("error"),
            )

    if not static_provider or not static_model:
        logger.warning(
            "try_select_model_for_task: no static_provider/static_model supplied; "
            "cannot fall back to local-static routing"
        )
        return None

    try:
        import routing_fallback
    except ImportError:
        logger.warning("try_select_model_for_task: routing_fallback module unavailable")
        return None

    try:
        return routing_fallback.local_static_route(
            task_signals,
            static_provider=static_provider,
            static_model=static_model,
            routing_profile=routing_profile,
            repo_root=repo_root,
        )
    except routing_fallback.LocalRoutingFallbackError as exc:
        logger.warning("try_select_model_for_task: local-static fallback failed: %s", exc)
        return None
    except (FileNotFoundError, ValueError) as exc:
        logger.warning(
            "try_select_model_for_task: local-static config invalid or missing: %s", exc
        )
        return None


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Coordinator HTTP bridge helper")
    parser.add_argument(
        "command",
        choices=["detect"],
        help="Bridge helper command",
    )
    parser.add_argument("--http-url", help="Coordinator HTTP base URL")
    parser.add_argument("--api-key", help="Coordinator API key")
    args = parser.parse_args(argv)

    if args.command == "detect":
        print(
            json.dumps(
                detect_coordination(http_url=args.http_url, api_key=args.api_key),
                indent=2,
                sort_keys=True,
            )
        )
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(_main())
