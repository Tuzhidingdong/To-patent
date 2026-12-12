"""Proxy-aware reusable HTTP transport for public patent search providers.

Precedence: explicit transport arguments > config > PATENT_SEARCH_PROXY >
scheme-specific HTTP_PROXY / HTTPS_PROXY. The implementation prefers httpx
connection pooling when available and retains a stdlib urllib fallback.
"""
from __future__ import annotations

import os
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Mapping
from urllib.parse import urlsplit

try:
    import httpx
except ImportError:  # pragma: no cover
    httpx = None


@dataclass(slots=True)
class HttpResponse:
    status: int
    body: str
    headers: dict[str, str]
    url: str


def _config_value(config: Any, *names: str) -> Any:
    if config is None:
        return None
    if isinstance(config, Mapping):
        for name in names:
            value = config.get(name)
            if value not in (None, ""):
                return value
        nested = config.get("http")
        if isinstance(nested, Mapping):
            for name in names:
                value = nested.get(name)
                if value not in (None, ""):
                    return value
    else:
        for name in names:
            value = getattr(config, name, None)
            if value not in (None, ""):
                return value
    return None


def resolve_proxies(config: Any = None, environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """Resolve per-scheme proxies, with explicit config taking precedence."""
    env = os.environ if environ is None else environ
    result: dict[str, str] = {}
    configured_map = None
    if isinstance(config, Mapping):
        configured_map = config.get("proxies")
        nested = config.get("http")
        if configured_map is None and isinstance(nested, Mapping):
            configured_map = nested.get("proxies")
    else:
        configured_map = getattr(config, "proxies", None) if config is not None else None
    if isinstance(configured_map, Mapping):
        for scheme in ("http", "https"):
            value = configured_map.get(scheme) or configured_map.get(f"{scheme}_proxy")
            if value:
                result[scheme] = str(value)

    configured_proxy = _config_value(config, "proxy", "patent_search_proxy")
    if configured_proxy:
        result.setdefault("http", str(configured_proxy))
        result.setdefault("https", str(configured_proxy))

    universal = env.get("PATENT_SEARCH_PROXY") or env.get("patent_search_proxy")
    if universal:
        result.setdefault("http", str(universal))
        result.setdefault("https", str(universal))
    for scheme in ("http", "https"):
        value = env.get(f"{scheme.upper()}_PROXY") or env.get(f"{scheme.lower()}_proxy")
        if value:
            result.setdefault(scheme, str(value))
    return result


def resolve_proxy(
    config: Any = None,
    environ: Mapping[str, str] | None = None,
    url: str | None = None,
) -> str | None:
    """Resolve a single proxy for a URL, or prefer HTTPS with no URL."""
    mapping = resolve_proxies(config, environ)
    if url:
        scheme = urlsplit(url).scheme.lower()
        if scheme in mapping:
            return mapping[scheme]
    return mapping.get("https") or mapping.get("http")


class HttpTransport:
    """GET/POST transport preserving the established HttpResponse contract."""

    def __init__(
        self,
        *,
        config: Any = None,
        timeout: float | None = None,
        proxy: str | None = None,
        proxies: Mapping[str, str] | None = None,
        backend: str | None = None,
        environ: Mapping[str, str] | None = None,
        client: Any = None,
    ):
        config_timeout = _config_value(config, "timeout", "timeout_seconds")
        env = os.environ if environ is None else environ
        timeout_value = timeout if timeout is not None else config_timeout
        if timeout_value is None:
            timeout_value = env.get("PATENT_SEARCH_HTTP_TIMEOUT") or 8.0
        self.timeout = max(0.5, float(timeout_value))

        self.proxies = resolve_proxies(config, environ={})
        if proxies:
            self.proxies.update({key: str(value) for key, value in proxies.items()})
        config_proxy = _config_value(config, "proxy", "patent_search_proxy")
        if config_proxy:
            self.proxies.setdefault("http", str(config_proxy))
            self.proxies.setdefault("https", str(config_proxy))
        if proxy:
            self.proxies["http"] = proxy
            self.proxies["https"] = proxy
        for scheme, value in resolve_proxies(environ=environ).items():
            self.proxies.setdefault(scheme, value)

        configured_backend = _config_value(config, "backend", "http_backend")
        self.backend = (backend or configured_backend or "auto").strip().lower()
        if self.backend not in {"auto", "httpx", "urllib"}:
            raise ValueError("backend must be auto, httpx, or urllib")
        if client is not None:
            self._client = client
            self.backend = "custom"
        elif self.backend == "httpx" and httpx is None:
            raise RuntimeError("HTTP backend httpx was requested but httpx is not installed")
        elif self.backend in {"auto", "httpx"} and httpx is not None:
            kwargs: dict[str, Any] = {
                "timeout": self.timeout,
                "follow_redirects": True,
                "trust_env": False,
            }
            unique = set(self.proxies.values())
            if len(unique) == 1:
                kwargs["proxy"] = next(iter(unique))
            elif self.proxies:
                kwargs["mounts"] = {
                    f"{scheme}://": httpx.HTTPTransport(proxy=proxy_url)
                    for scheme, proxy_url in self.proxies.items()
                }
            self._client = httpx.Client(**kwargs)
            self.backend = "httpx"
        else:
            self._client = urllib.request.build_opener(urllib.request.ProxyHandler(self.proxies))
            self.backend = "urllib"

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        body: bytes | None = None,
        timeout: float | None = None,
    ) -> HttpResponse:
        request_timeout = max(0.5, float(timeout if timeout is not None else self.timeout))
        try:
            if self.backend in {"httpx", "custom"}:
                response = self._client.request(
                    method.upper(), url, headers=headers or {}, content=body, timeout=request_timeout
                )
                return HttpResponse(
                    status=int(response.status_code),
                    body=response.text,
                    headers={key.lower(): value for key, value in response.headers.items()},
                    url=str(response.url),
                )

            request = urllib.request.Request(
                url, data=body, headers=headers or {}, method=method.upper()
            )
            try:
                response = self._client.open(request, timeout=request_timeout)
            except urllib.error.HTTPError as exc:
                # Preserve status/body so callers can distinguish 412 and login pages.
                response = exc
            with response:
                payload = response.read(6_000_000)
                return HttpResponse(
                    status=int(response.status),
                    body=payload.decode("utf-8", errors="replace"),
                    headers={key.lower(): value for key, value in response.headers.items()},
                    url=response.geturl(),
                )
        except Exception as exc:
            if httpx is not None and isinstance(exc, httpx.TimeoutException):
                raise RuntimeError(f"request timeout for {url}: {exc}") from exc
            if isinstance(exc, (TimeoutError, socket.timeout)):
                raise RuntimeError(f"request timeout for {url}: {exc}") from exc
            if isinstance(exc, urllib.error.URLError):
                reason = getattr(exc, "reason", "")
                if isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in str(reason).casefold():
                    raise RuntimeError(f"request timeout for {url}: {reason}") from exc
                raise RuntimeError(f"request failed for {url}: {exc}") from exc
            if isinstance(exc, OSError):
                raise RuntimeError(f"request failed for {url}: {exc}") from exc
            raise

    def get(
        self, url: str, *, headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> HttpResponse:
        return self.request("GET", url, headers=headers, timeout=timeout)

    def post(
        self, url: str, *, headers: dict[str, str] | None = None,
        body: bytes | None = None, timeout: float | None = None,
    ) -> HttpResponse:
        return self.request("POST", url, headers=headers, body=body, timeout=timeout)

    def close(self) -> None:
        if self.backend in {"httpx", "custom"} and hasattr(self._client, "close"):
            self._client.close()

    def __enter__(self) -> "HttpTransport":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()
