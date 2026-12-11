"""A small JSON client with a shared connection pool, retries and explicit error types."""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


class UpstreamError(RuntimeError):
    """An upstream returned something we cannot use. Carries what we know about it."""

    def __init__(self, message: str, *, source: str, status: int | None = None, body: str = ""):
        super().__init__(message)
        self.source = source
        self.status = status
        self.body = body[:400]

    def as_dict(self) -> dict[str, Any]:
        return {"source": self.source, "status": self.status, "message": str(self), "body": self.body}


class JsonClient:
    def __init__(self, timeout: float = 14.0, retries: int = 2, backoff: float = 0.6):
        self.timeout = timeout
        self.retries = retries
        self.backoff = backoff
        self._lock = threading.Lock()
        self._calls = 0

    @property
    def calls(self) -> int:
        with self._lock:
            return self._calls

    def _once(self, url: str, *, headers: dict[str, str] | None = None,
              data: bytes | None = None, method: str | None = None) -> Any:
        req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
        if data is not None and "Content-Type" not in (headers or {}):
            req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=self.timeout) as response:
            raw = response.read().decode("utf-8", "replace")
        if not raw.strip():
            return {}
        return json.loads(raw)

    def get(self, url: str, *, headers: dict[str, str] | None = None, source: str = "") -> Any:
        return self._request(url, headers=headers, source=source or url)

    def get_json(self, url: str, params: dict[str, Any] | None = None, *,
                 headers: dict[str, str] | None = None, source: str = "") -> Any:
        if params:
            url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        return self._request(url, headers=headers, source=source or url)

    def post_json(self, url: str, payload: Any, *, headers: dict[str, str] | None = None,
                  source: str = "") -> Any:
        body = json.dumps(payload).encode()
        return self._request(url, headers=headers, data=body, method="POST",
                             source=source or url)

    def _request(self, url: str, *, headers: dict[str, str] | None = None,
                 data: bytes | None = None, method: str | None = None, source: str) -> Any:
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            with self._lock:
                self._calls += 1
            try:
                return self._once(url, headers=headers, data=data, method=method)
            except urllib.error.HTTPError as exc:
                body = ""
                try:
                    body = exc.read().decode("utf-8", "replace")
                except Exception:  # pragma: no cover - body already consumed
                    pass
                last = UpstreamError(f"HTTP {exc.code} from {source}", source=source,
                                     status=exc.code, body=body)
                if exc.code in (400, 401, 403, 404, 422):
                    raise last
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
                last = UpstreamError(f"{type(exc).__name__} from {source}: {exc}", source=source)
            if attempt < self.retries:
                time.sleep(self.backoff * (attempt + 1))
        raise last if last else UpstreamError(f"unreachable: {source}", source=source)
