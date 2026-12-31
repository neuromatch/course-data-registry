"""`registry validate` CLI tests."""

import io
import time
from argparse import Namespace
from contextlib import redirect_stdout
from pathlib import Path

from registry_tools.cli import cmd_validate

SHA = "3f5a9c" + "0" * 58

GOOD = f"""\
schema_version: 1
files:
  cn/w1d2/example_spikes.npz:
    sha256: {SHA}
    urls:
      - https://zenodo.org/records/1234567/files/example_spikes.npz?download=1
    licence: CC-BY-4.0
    status: active
"""


def _run(tmp_path: Path, text: str) -> tuple[int, str]:
    reg = tmp_path / "registry.yaml"
    reg.write_text(text)
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = cmd_validate(Namespace(path=reg))
    return code, buf.getvalue()


def test_validate_ok_exits_zero(tmp_path):
    code, out = _run(tmp_path, GOOD)
    assert code == 0
    assert "OK" in out


def test_validate_problems_one_line_each(tmp_path):
    bad = (
        GOOD.replace("    licence: CC-BY-4.0\n", "")  # active without licence
        .replace(SHA, "z" * 64)  # not hex
        .replace(
            "https://zenodo.org/records/1234567/files/example_spikes.npz?download=1",
            "http://zenodo.org/records/1234567/files/example_spikes.npz?download=1",
        )
    )
    code, out = _run(tmp_path, bad)
    assert code == 1
    lines = [line for line in out.splitlines() if line.startswith("cn/")]
    assert len(lines) == 3, out
    assert all("cn/w1d2/example_spikes.npz" in line for line in lines)


def test_validate_missing_file_exits_one(tmp_path):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = cmd_validate(Namespace(path=tmp_path / "nope.yaml"))
    assert code == 1
    assert "nope.yaml" in buf.getvalue()


def test_validate_duplicate_key_exits_one(tmp_path):
    dup = GOOD + f"""\
  cn/w1d2/example_spikes.npz:
    sha256: {SHA}
    urls:
      - https://zenodo.org/records/2/files/example_spikes.npz?download=1
    licence: CC-BY-4.0
    status: active
"""
    code, out = _run(tmp_path, dup)
    assert code == 1
    assert "duplicate" in out.lower()


def test_validate_5000_entries_under_5_seconds(tmp_path):
    import hashlib

    entries = []
    for i in range(5000):
        key = f"cn/w{1 + i // 2000}d1/file_{i:05d}.npz"  # sorts monotonically
        digest = hashlib.sha256(str(i).encode()).hexdigest()
        entries.append(
            f"  {key}:\n"
            f"    sha256: {digest}\n"
            f"    urls:\n"
            f"      - https://zenodo.org/records/1/files/file_{i:05d}.npz?download=1\n"
            f"    licence: CC-BY-4.0\n"
            f"    status: active\n"
        )
    reg = tmp_path / "registry.yaml"
    reg.write_text("schema_version: 1\nfiles:\n" + "".join(entries))

    start = time.monotonic()
    code = cmd_validate(Namespace(path=reg))
    elapsed = time.monotonic() - start
    assert code == 0
    assert elapsed < 5.0, f"validate took {elapsed:.1f}s for 5,000 entries"
