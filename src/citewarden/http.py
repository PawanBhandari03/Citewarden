"""HTTP with the reliability features built in.

- timeout on every request
- retry with exponential backoff + jitter on 429 / 5xx / network errors
- per-host circuit breaker (3 consecutive failures -> host skipped for 60 s)
- per-host politeness throttle (arXiv ToU: max 1 request every 3 s, one connection)
- record / replay of responses as fixtures, so tests and judges can run fully offline
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import random
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import httpx

USER_AGENT = "Citewarden/0.1 (research agent; https://github.com/PawanBhandari03/Citewarden)"

# host -> minimum seconds between requests (enforced with one lock = one connection)
THROTTLE: dict[str, float] = {
    "export.arxiv.org": 3.1,                    # arXiv ToU: 1 request / 3 s
    "arxiv.org": 3.1,                           # same rule for PDF downloads
    "generativelanguage.googleapis.com": 4.2,   # Gemini free tier: stay under ~15 requests/min
    "api.groq.com": 2.1,                        # Groq free tier: 30 requests/min
}


class HttpError(Exception):
    def __init__(self, msg: str, status: int | None = None) -> None:
        super().__init__(msg)
        self.status = status


class OfflineMiss(HttpError):
    """Offline mode and no recorded fixture for this request."""


class CircuitOpen(HttpError):
    """Host failed repeatedly; skipped for a cool-down period."""


@dataclass
class Response:
    status: int
    text: str
    url: str
    from_fixture: bool = False

    def json(self):
        return json.loads(self.text)


class _Breaker:
    def __init__(self, threshold: int = 3, cooldown: float = 60.0) -> None:
        self.threshold, self.cooldown = threshold, cooldown
        self.failures: dict[str, int] = {}
        self.opened_at: dict[str, float] = {}

    def check(self, host: str) -> None:
        opened = self.opened_at.get(host)
        if opened is not None:
            if time.monotonic() - opened < self.cooldown:
                raise CircuitOpen(f"circuit open for {host}")
            self.opened_at.pop(host, None)
            self.failures[host] = 0

    def ok(self, host: str) -> None:
        self.failures[host] = 0

    def fail(self, host: str) -> None:
        self.failures[host] = self.failures.get(host, 0) + 1
        if self.failures[host] >= self.threshold:
            self.opened_at[host] = time.monotonic()


def fixture_key(method: str, url: str, body: dict | None) -> str:
    raw = method.upper() + " " + url + " " + json.dumps(body or {}, sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


class Http:
    def __init__(self, fixtures_dir: Path, *, offline: bool = False, record: bool = False,
                 retries: int = 3, timeout: float = 20.0) -> None:
        self.fixtures_dir = fixtures_dir
        self.offline = offline
        self.record = record
        self.retries = retries
        self.timeout = timeout
        self.breaker = _Breaker()
        self._locks: dict[str, asyncio.Lock] = {}
        self._last: dict[str, float] = {}
        self.on_retry = None  # optional callback(host, attempt, reason, wait)

    def _fixture_path(self, method: str, url: str, body: dict | None) -> Path:
        return self.fixtures_dir / f"{fixture_key(method, url, body)}.json"

    def _load_fixture(self, path: Path) -> Response | None:
        if path.exists():
            d = json.loads(path.read_text(encoding="utf-8"))
            return Response(d["status"], d["text"], d["url"], from_fixture=True)
        return None

    async def request(self, method: str, url: str, *, params: dict | None = None,
                      json_body: dict | None = None, headers: dict | None = None,
                      fixture_headers_ignored: bool = True) -> Response:
        full_url = str(httpx.URL(url, params=params)) if params else url
        fpath = self._fixture_path(method, full_url, json_body)

        if self.offline:
            fx = self._load_fixture(fpath)
            if fx is None:
                raise OfflineMiss(f"offline and no fixture for {method} {full_url}")
            return fx

        host = urlparse(full_url).netloc
        self.breaker.check(host)
        lock = self._locks.setdefault(host, asyncio.Lock())
        hdrs = {"User-Agent": USER_AGENT, **(headers or {})}

        last_exc: Exception | None = None
        for attempt in range(1, self.retries + 1):
            async with lock:  # one connection per host
                gap = THROTTLE.get(host, 0.0)
                wait = self._last.get(host, 0.0) + gap - time.monotonic()
                if wait > 0:
                    await asyncio.sleep(wait)
                try:
                    async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=True) as client:
                        r = await client.request(method, full_url, json=json_body, headers=hdrs)
                    self._last[host] = time.monotonic()
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    self._last[host] = time.monotonic()
                    last_exc = HttpError(f"{type(exc).__name__}: {exc}")
                    r = None
            if r is not None:
                if r.status_code < 400 or r.status_code in (400, 401, 403, 404):
                    # 4xx (except 429) are not retried: the request itself is wrong
                    self.breaker.ok(host)
                    resp = Response(r.status_code, r.text, full_url)
                    if self.record and r.status_code < 400:
                        self.fixtures_dir.mkdir(parents=True, exist_ok=True)
                        fpath.write_text(json.dumps({"status": r.status_code, "text": r.text, "url": full_url}),
                                         encoding="utf-8")
                    return resp
                last_exc = HttpError(f"HTTP {r.status_code}", r.status_code)
            if attempt < self.retries:
                backoff = min(30.0, (2 ** attempt)) + random.uniform(0, 0.5)
                retry_after = None
                if r is not None and r.headers.get("retry-after", "").isdigit():
                    retry_after = float(r.headers["retry-after"])
                delay = min(60.0, retry_after or backoff)
                if self.on_retry:
                    self.on_retry(host, attempt, str(last_exc), delay)
                await asyncio.sleep(delay)

        self.breaker.fail(host)
        # last resort: a recorded copy is better than nothing (marked from_fixture)
        fx = self._load_fixture(fpath)
        if fx is not None:
            return fx
        raise last_exc or HttpError("request failed")

    async def get(self, url: str, **kw) -> Response:
        return await self.request("GET", url, **kw)

    async def post(self, url: str, **kw) -> Response:
        return await self.request("POST", url, **kw)

    async def download(self, url: str, dest: Path, *, max_bytes: int = 30_000_000,
                       expect_pdf: bool = True) -> int:
        """Stream a binary file to `dest` with the same throttle, retries and circuit breaker.

        Refuses files larger than `max_bytes` and (by default) anything that is not a PDF.
        Returns the number of bytes written. Offline mode never downloads (raises OfflineMiss).
        """
        if self.offline:
            raise OfflineMiss(f"offline: not downloading {url}")
        host = urlparse(url).netloc
        self.breaker.check(host)
        lock = self._locks.setdefault(host, asyncio.Lock())
        last_exc: Exception | None = None
        for attempt in range(1, self.retries + 1):
            async with lock:
                wait = self._last.get(host, 0.0) + THROTTLE.get(host, 0.0) - time.monotonic()
                if wait > 0:
                    await asyncio.sleep(wait)
                tmp = dest.with_suffix(dest.suffix + ".part")
                try:
                    async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
                        async with client.stream("GET", url, headers={"User-Agent": USER_AGENT}) as r:
                            self._last[host] = time.monotonic()
                            if r.status_code >= 400:
                                last_exc = HttpError(f"HTTP {r.status_code}", r.status_code)
                                if r.status_code in (400, 401, 403, 404):
                                    raise last_exc
                            else:
                                size = 0
                                dest.parent.mkdir(parents=True, exist_ok=True)
                                with tmp.open("wb") as fh:
                                    async for chunk in r.aiter_bytes():
                                        size += len(chunk)
                                        if size > max_bytes:
                                            raise HttpError(f"file larger than {max_bytes // 1_000_000} MB")
                                        fh.write(chunk)
                                with tmp.open("rb") as fh:
                                    head = fh.read(5)
                                if expect_pdf and head != b"%PDF-":
                                    raise HttpError("downloaded file is not a PDF")
                                tmp.replace(dest)
                                self.breaker.ok(host)
                                return size
                except HttpError as exc:
                    tmp.unlink(missing_ok=True)
                    if exc.status in (400, 401, 403, 404) or "not a PDF" in str(exc) or "larger than" in str(exc):
                        raise
                    last_exc = exc
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    tmp.unlink(missing_ok=True)
                    self._last[host] = time.monotonic()
                    last_exc = HttpError(f"{type(exc).__name__}: {exc}")
            if attempt < self.retries:
                delay = min(30.0, 2 ** attempt) + random.uniform(0, 0.5)
                if self.on_retry:
                    self.on_retry(host, attempt, str(last_exc), delay)
                await asyncio.sleep(delay)
        self.breaker.fail(host)
        raise last_exc or HttpError("download failed")
