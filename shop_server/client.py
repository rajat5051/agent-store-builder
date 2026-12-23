"""Small stdlib HTTP client used by the verifiers and the Tester."""

from __future__ import annotations

import json
import urllib.error
import urllib.request

_UNSET = object()


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None


class ApiClient:
    def __init__(self, base_url: str, timeout: float = 15.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.token: str | None = None
        self._plain = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
        self._follow = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(self, method: str, path: str, body: object = _UNSET, token: object = _UNSET,
                headers: dict[str, str] | None = None, follow: bool = False) -> tuple[int, dict[str, str], bytes]:
        url = path if path.startswith("http") else self.base_url + path
        data: bytes | None
        header_map = {"Accept": "application/json"}
        if headers:
            header_map.update(headers)
        if body is _UNSET or body is None:
            data = b"" if method in ("POST", "PATCH", "PUT") else None
            if method in ("POST", "PATCH", "PUT") and body is None:
                header_map.setdefault("Content-Type", "application/json")
        else:
            data = json.dumps(body).encode("utf-8")
            header_map["Content-Type"] = "application/json"
        effective_token = self.token if token is _UNSET else token
        if effective_token:
            header_map["Authorization"] = f"Bearer {effective_token}"
        request = urllib.request.Request(url, data=data, method=method, headers=header_map)
        opener = self._follow if follow else self._plain
        try:
            with opener.open(request, timeout=self.timeout) as response:
                raw = response.read()
                return int(response.status), {k.lower(): v for k, v in response.headers.items()}, raw
        except urllib.error.HTTPError as error:
            raw = error.read()
            return int(error.code), {k.lower(): v for k, v in error.headers.items()}, raw
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            raise ConnectionError(f"request failed: {method} {url}: {error}") from error

    def json(self, method: str, path: str, body: object = _UNSET, token: object = _UNSET,
             headers: dict[str, str] | None = None, follow: bool = False) -> tuple[int, object]:
        status, _, raw = self.request(method, path, body=body, token=token, headers=headers, follow=follow)
        if not raw:
            return status, None
        try:
            return status, json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return status, raw.decode("utf-8", "replace")

    def get(self, path: str, token: object = _UNSET) -> tuple[int, object]:
        return self.json("GET", path, token=token)

    def post(self, path: str, body: object = None, token: object = _UNSET) -> tuple[int, object]:
        return self.json("POST", path, body=body, token=token)

    def patch(self, path: str, body: object = None, token: object = _UNSET) -> tuple[int, object]:
        return self.json("PATCH", path, body=body, token=token)

    def text(self, path: str, token: object = _UNSET) -> tuple[int, dict[str, str], str]:
        status, headers, raw = self.request("GET", path, token=token)
        return status, headers, raw.decode("utf-8", "replace")

    def login(self, passcode: str) -> tuple[int, object]:
        status, payload = self.post("/api/admin/login", {"passcode": passcode}, token=None)
        if status == 200 and isinstance(payload, dict):
            session = payload.get("session") or {}
            self.token = session.get("token")
        return status, payload
