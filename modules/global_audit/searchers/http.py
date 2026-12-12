"""Small stdlib-only HTTP transport with bounded timeouts."""

from __future__ import annotations

import urllib.error
import urllib.request
from dataclasses import dataclass


@dataclass(slots=True)
class HttpResponse:
    status: int
    body: str
    headers: dict[str, str]
    url: str


class HttpTransport:
    def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        body: bytes | None = None,
        timeout: float = 8.0,
    ) -> HttpResponse:
        request = urllib.request.Request(
            url,
            data=body,
            headers=headers or {},
            method=method.upper(),
        )
        try:
            with urllib.request.urlopen(request, timeout=max(0.5, timeout)) as response:
                payload = response.read(6_000_000)
                return HttpResponse(
                    status=int(response.status),
                    body=payload.decode("utf-8", errors="replace"),
                    headers={key.lower(): value for key, value in response.headers.items()},
                    url=response.geturl(),
                )
        except urllib.error.HTTPError as exc:
            payload = exc.read(1_000_000)
            raise RuntimeError(
                f"HTTP {exc.code} from {url}: {payload.decode('utf-8', errors='replace')[:500]}"
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise RuntimeError(f"request failed for {url}: {exc}") from exc

    def get(self, url: str, *, headers: dict[str, str] | None = None,
            timeout: float = 8.0) -> HttpResponse:
        return self.request("GET", url, headers=headers, timeout=timeout)

    def post(self, url: str, *, headers: dict[str, str] | None = None,
             body: bytes | None = None, timeout: float = 8.0) -> HttpResponse:
        return self.request("POST", url, headers=headers, body=body, timeout=timeout)
