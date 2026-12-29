"""HTTP client for the engine's FastAPI service.

The service is started with ``python -m battle_simulator --serve --port 8100``
and keeps game data warm across requests.

Only this module talks to the engine over the network, and only ``tools.py``
constructs the argv it sends. Nothing here accepts caller-supplied argv.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass

DEFAULT_BASE_URL = "http://127.0.0.1:8100"

#: Env vars, matching the engine service's own names.
BASE_URL_ENV = "SIM_SERVICE_URL"
API_KEY_ENV = "SIM_SERVICE_API_KEY"

#: Head-room over the engine-side timeout, so the socket never fires first.
SOCKET_TIMEOUT_MARGIN_S = 10.0


class EngineError(RuntimeError):
    """The engine service refused, failed, or could not be reached."""


@dataclass(frozen=True)
class EngineClient:
    """Thin, dependency-free client. Stdlib only, so this stays deployable."""

    base_url: str = DEFAULT_BASE_URL
    api_key: str | None = None
    timeout_s: float = 30.0

    @classmethod
    def from_env(cls) -> "EngineClient":
        return cls(
            base_url=os.environ.get(BASE_URL_ENV, DEFAULT_BASE_URL).rstrip("/"),
            api_key=os.environ.get(API_KEY_ENV) or None,
        )

    def _request(
        self, method: str, path: str, payload: dict | None = None, timeout_s: float | None = None
    ) -> dict:
        url = f"{self.base_url}{path}"
        data = json.dumps(payload).encode() if payload is not None else None
        headers = {"Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout_s or self.timeout_s) as resp:
                body = resp.read().decode()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:500]
            raise EngineError(f"{method} {path} -> HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise EngineError(
                f"Cannot reach the engine service at {self.base_url} ({exc.reason}). "
                f"Start it with 'python -m battle_simulator.server', or set {BASE_URL_ENV}."
            ) from exc
        except TimeoutError as exc:
            # A socket read timeout raises TimeoutError, which is NOT a URLError
            # subclass. Without this it escapes EngineError and crashes the
            # MCP call handler instead of returning a tool error.
            raise EngineError(
                f"{method} {path} timed out after "
                f"{timeout_s or self.timeout_s:.0f}s against {self.base_url}."
            ) from exc
        except OSError as exc:
            raise EngineError(f"{method} {path} failed against {self.base_url}: {exc}") from exc

        if not body:
            return {}
        try:
            return json.loads(body)
        except json.JSONDecodeError as exc:
            raise EngineError(f"{method} {path} returned non-JSON: {body[:200]}") from exc

    def health(self) -> dict:
        return self._request("GET", "/health")

    def capabilities(self) -> dict:
        return self._request("GET", "/capabilities")

    def simulate(self, argv: list[str], *, trace_cap: int, timeout_ms: int) -> dict:
        """Run a simulation.

        ``argv`` MUST come from ``tools.build_trace_argv``. The production
        service rejects the path-reading flags (--data-root,
        --parity-input-file) with 400 FORBIDDEN_PRODUCTION_OPTION, so this is
        not the arbitrary-read boundary; it is the bounds boundary. A
        caller-supplied list would still carry caller-chosen turn counts, trace
        caps and timeouts past the validation in ``tools`` -- though the engine
        enforces its own (looser) caps on those too, so the gap is a wider
        bound, not an unbounded one; roster ids are not narrowed by ``tools``
        at all, since both load from the same engine data root.
        """
        # The socket budget must exceed the engine-side budget, or a slow but
        # healthy simulation surfaces as "cannot reach the engine service" and
        # the upper end of the allowed timeout range is unreachable.
        socket_timeout = max(self.timeout_s, timeout_ms / 1000 + SOCKET_TIMEOUT_MARGIN_S)
        return self._request(
            "POST",
            "/simulate",
            {"argv": argv, "traceCap": trace_cap, "timeoutMs": timeout_ms},
            timeout_s=socket_timeout,
        )
