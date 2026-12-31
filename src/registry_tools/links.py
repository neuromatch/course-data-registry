"""`registry check-links`: verify every download URL in the registry.

HEAD (following redirects) per URL; 405/501 falls back to a 1-byte ranged
GET; 429/5xx/connection errors retry with 0.5s x 2^attempt backoff; at most
one request per second per host. `--changed BASE_REF` (or `verify_sha`) puts
the check in full mode: download in full and compare the SHA-256.
"""

import hashlib
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import requests

from registry_tools.model import RegistryLoadError, changed_keys, load_registry

CHUNK_SIZE = 1024 * 1024


class RateLimiter:
    """At most one request per `interval` seconds per host."""

    def __init__(self, interval: float = 1.0, clock=time.monotonic, sleep=time.sleep):
        self.interval = interval
        self._clock = clock
        self._sleep = sleep
        self._last: dict[str, float] = {}

    def wait(self, host: str) -> None:
        """Block until this host's rate budget allows another request."""
        last = self._last.get(host)
        now = self._clock()
        if last is not None:
            wait_for = last + self.interval - now
            if wait_for > 0:
                self._sleep(wait_for)
        self._last[host] = self._clock()


@dataclass
class LinkResult:
    """The outcome of checking one URL."""

    key: str
    url: str
    status: int | None
    ok: bool
    error: str | None
    sha256_ok: bool | None


def check_link(
    url: str,
    session: requests.Session,
    limiter: RateLimiter | None = None,
    timeout: float = 30.0,
    retries: int = 3,
    sleep=time.sleep,
) -> LinkResult:
    """Check one URL: HEAD with redirects; ranged-GET fallback; retries."""
    host = urlparse(url).netloc
    error: str | None = None
    for attempt in range(retries + 1):
        if limiter is not None:
            limiter.wait(host)
        try:
            response = session.head(url, allow_redirects=True, timeout=timeout)
            if response.status_code in (405, 501):
                if limiter is not None:
                    limiter.wait(host)
                response = session.get(
                    url, headers={"Range": "bytes=0-0"}, allow_redirects=True, timeout=timeout
                )
            if response.status_code == 429 or response.status_code >= 500:
                error = f"HTTP {response.status_code}"
                sleep(0.5 * 2**attempt)
                continue
            ok = response.status_code < 400
            return LinkResult(
                key="",
                url=url,
                status=response.status_code,
                ok=ok,
                error=None if ok else f"HTTP {response.status_code}",
                sha256_ok=None,
            )
        except requests.RequestException as exc:
            error = str(exc)
            sleep(0.5 * 2**attempt)
    return LinkResult(key="", url=url, status=None, ok=False, error=error, sha256_ok=None)


def _stream_sha256(url: str, session: requests.Session, timeout: float = 120.0) -> str:
    digest = hashlib.sha256()
    with session.get(url, stream=True, timeout=timeout) as response:
        response.raise_for_status()
        for chunk in response.iter_content(chunk_size=CHUNK_SIZE):
            if chunk:
                digest.update(chunk)
    return digest.hexdigest()


def check_registry(
    registry,
    session: requests.Session | None = None,
    limiter: RateLimiter | None = None,
    changed: set[str] | None = None,
    verify_sha: bool = False,
) -> list[LinkResult]:
    """Check every URL of every (optionally changed) registry entry."""
    sess = session or requests.Session()
    if limiter is None:
        limiter = RateLimiter()
    full_mode = verify_sha or changed is not None

    results: list[LinkResult] = []
    for key, entry in registry.files.items():
        if changed is not None and key not in changed:
            continue
        for url in entry.get("urls") or []:
            result = check_link(url, sess, limiter)
            result.key = key
            if full_mode and result.ok:
                result.sha256_ok = _stream_sha256(url, sess) == (entry.get("sha256") or "")
            results.append(result)
    return results


def write_report(results: list[LinkResult], path: Path) -> None:
    """Write a Markdown table: key | link | status | error."""
    lines = [
        "# Link check report",
        "",
        "| key | link | status | error |",
        "| --- | --- | --- | --- |",
    ]
    for result in results:
        status = "" if result.status is None else str(result.status)
        error = result.error or ""
        if result.sha256_ok is False:
            error = f"{error}; " if error else ""
            error += "sha256 mismatch"
        lines.append(f"| {result.key} | {result.url} | {status} | {error} |")
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def cmd_check_links(argv, session: requests.Session | None = None) -> int:
    """Check every download link in the registry."""
    registry_path = Path("registry.yaml")
    try:
        registry = load_registry(registry_path)
    except RegistryLoadError as exc:
        print(f"{registry_path}: {exc}")
        return 1

    changed: set[str] | None = None
    if argv.changed:
        try:
            changed = changed_keys(argv.changed, registry_path)
        except RegistryLoadError as exc:
            print(f"{registry_path}: {exc}")
            return 1

    results = check_registry(
        registry, session=session, changed=changed, verify_sha=bool(argv.changed)
    )
    bad = [r for r in results if not r.ok or r.sha256_ok is False]
    for result in bad:
        detail = result.error or f"HTTP {result.status}"
        if result.sha256_ok is False:
            detail += "; sha256 mismatch"
        print(f"{result.key}: {result.url} -> {detail}")
    if argv.report:
        write_report(results, Path(argv.report))
    print(f"{len(results)} link(s) checked, {len(bad)} failed")
    return 1 if bad else 0
