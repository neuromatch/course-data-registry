"""`registry check-links` tests: a threaded http.server, no real internet."""

import hashlib
import http.server
import threading
from argparse import Namespace
from pathlib import Path

import pytest
import requests

from registry_tools.links import (
    LinkResult,
    RateLimiter,
    check_link,
    check_registry,
    cmd_check_links,
    write_report,
)
from registry_tools.model import load_registry

OK_DATA = b"OKDATA"
WRONG_DATA = b"WRONGBYTES"
OK_SHA = hashlib.sha256(OK_DATA).hexdigest()


class Handler(http.server.BaseHTTPRequestHandler):
    counts: dict = {}
    ranges: list = []

    def log_message(self, *args):
        pass

    def do_HEAD(self):
        self._respond(head_only=True)

    def do_GET(self):
        self._respond(head_only=False)

    def _respond(self, head_only: bool):
        path = self.path.split("?")[0]
        if path == "/redirect.npz":
            self.send_response(301)
            self.send_header("Location", "/ok.npz")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path == "/ratelimited.npz":
            self.counts[path] = self.counts.get(path, 0) + 1
            if self.counts[path] == 1:
                self.send_response(429)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
        if path == "/nohead.npz" and head_only:
            self.send_response(405)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if path == "/nohead.npz":
            Handler.ranges.append(self.headers.get("Range"))
        body = self._body(path)
        if body is None:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if not head_only:
            self.wfile.write(body)

    @staticmethod
    def _body(path):
        return {
            "/ok.npz": OK_DATA,
            "/b.npz": OK_DATA,
            "/wrong.npz": WRONG_DATA,
            "/nohead.npz": OK_DATA,
            "/ratelimited.npz": OK_DATA,
        }.get(path)


@pytest.fixture
def server():
    Handler.counts = {}
    Handler.ranges = []
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def _registry_text(base: str, keys: dict[str, str]) -> str:
    """keys: registry key -> server path"""
    lines = ["schema_version: 1", "files:"]
    for key, path in sorted(keys.items()):
        lines += [
            f"  {key}:",
            f"    sha256: {OK_SHA}",
            "    urls:",
            f"      - {base}{path}",
            "    licence: CC-BY-4.0",
            "    status: active",
        ]
    return "\n".join(lines) + "\n"


# --- check_link ---------------------------------------------------------------


def test_ok_link(server):
    session = requests.Session()
    result = check_link(f"{server}/ok.npz", session, RateLimiter(interval=0.0))
    assert result.ok and result.status == 200 and result.error is None


def test_redirect_followed(server):
    result = check_link(f"{server}/redirect.npz", requests.Session(), RateLimiter(interval=0.0))
    assert result.ok and result.status == 200


def test_missing_link_fails(server):
    result = check_link(f"{server}/missing.npz", requests.Session(), RateLimiter(interval=0.0))
    assert not result.ok and result.status == 404


def test_rate_limited_retries_then_succeeds(server):
    sleeps = []
    result = check_link(
        f"{server}/ratelimited.npz", requests.Session(), RateLimiter(interval=0.0),
        retries=3, sleep=sleeps.append,
    )
    assert result.ok and result.status == 200
    assert sleeps == [0.5]  # one retry after the 429


def test_head_refused_falls_back_to_get(server):
    result = check_link(f"{server}/nohead.npz", requests.Session(), RateLimiter(interval=0.0))
    assert result.ok and result.status == 200
    assert Handler.ranges and Handler.ranges[0] == "bytes=0-0"


# --- rate limiter ---------------------------------------------------------------


def test_rate_limiter_paces_per_host():
    sleeps = []
    limiter = RateLimiter(interval=1.0, clock=lambda: 0.0, sleep=sleeps.append)
    limiter.wait("a")
    limiter.wait("a")
    limiter.wait("a")
    assert sum(sleeps) >= 2.0  # second and third requests each waited one interval
    before = sum(sleeps)
    limiter.wait("b")  # a different host has its own budget
    assert sum(sleeps) == before


# --- check_registry / full mode ---------------------------------------------------


def test_full_mode_checks_sha256(tmp_path, server):
    text = _registry_text(server, {"cn/w1d2/ok.npz": "/ok.npz", "cn/w1d2/wrong.npz": "/wrong.npz"})
    reg_path = tmp_path / "registry.yaml"
    reg_path.write_text(text)
    registry = load_registry(reg_path)
    results = check_registry(registry, verify_sha=True)
    by_key = {r.key: r for r in results}
    assert by_key["cn/w1d2/ok.npz"].sha256_ok is True
    assert by_key["cn/w1d2/wrong.npz"].sha256_ok is False


def test_quick_mode_skips_sha(tmp_path, server):
    text = _registry_text(server, {"cn/w1d2/wrong.npz": "/wrong.npz"})
    reg_path = tmp_path / "registry.yaml"
    reg_path.write_text(text)
    results = check_registry(load_registry(reg_path))
    assert results[0].sha256_ok is None  # not checked in quick mode


# --- report -------------------------------------------------------------------------


def test_report_markdown(tmp_path):
    results = [
        LinkResult(key="cn/w1d2/a.npz", url="https://x/a", status=200, ok=True,
                   error=None, sha256_ok=None),
        LinkResult(key="cn/w1d2/b.npz", url="https://x/b", status=404, ok=False,
                   error="HTTP 404", sha256_ok=None),
    ]
    path = tmp_path / "report.md"
    write_report(results, path)
    text = path.read_text()
    assert "| key | link | status | error |" in text
    assert "cn/w1d2/a.npz" in text and "https://x/a" in text
    assert "HTTP 404" in text


# --- cmd_check_links ------------------------------------------------------------------


class SpySession:
    def __init__(self, inner):
        self.inner = inner
        self.urls = []

    def head(self, url, **kwargs):
        self.urls.append(url)
        return self.inner.head(url, **kwargs)

    def get(self, url, **kwargs):
        self.urls.append(url)
        return self.inner.get(url, **kwargs)


def _git(repo: Path, *args):
    import os
    import subprocess

    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
    }
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, env=env)


def test_changed_mode_uses_git(tmp_path, monkeypatch, server, capsys):
    text = _registry_text(server, {"cn/w1d2/a.npz": "/ok.npz", "cn/w1d2/b.npz": "/b.npz"})
    reg = tmp_path / "registry.yaml"
    reg.write_text(text)
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "v1")

    # change a.npz (add used_by) and add c.npz
    changed_text = text.replace(
        "    licence: CC-BY-4.0", "    used_by: [W1D2_Tutorial1]\n    licence: CC-BY-4.0", 1
    ) + _registry_text(server, {"cn/w1d3/c.npz": "/ok.npz"}).split("files:\n", 1)[1]
    reg.write_text(changed_text)
    monkeypatch.chdir(tmp_path)

    spy = SpySession(requests.Session())
    code = cmd_check_links(Namespace(changed="HEAD", report=None), session=spy)
    out = capsys.readouterr().out
    assert code == 0, out
    assert any(u.endswith("/ok.npz") for u in spy.urls)  # a and c were checked
    assert not any("/b.npz" in u for u in spy.urls)  # b was not


def test_exit_codes(tmp_path, monkeypatch, server, capsys):
    text = _registry_text(server, {"cn/w1d2/ok.npz": "/ok.npz", "cn/w1d2/missing.npz": "/missing.npz"})
    reg = tmp_path / "registry.yaml"
    reg.write_text(text)
    monkeypatch.chdir(tmp_path)

    report = tmp_path / "report.md"
    code = cmd_check_links(Namespace(changed=None, report=report))
    assert code == 1
    out = capsys.readouterr().out
    assert "cn/w1d2/missing.npz" in out
    assert report.exists()

    reg.write_text(_registry_text(server, {"cn/w1d2/ok.npz": "/ok.npz"}))
    code = cmd_check_links(Namespace(changed=None, report=None))
    assert code == 0
