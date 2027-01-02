"""`registry add-entry` tests: offline, mocked Zenodo + Mirror."""

import hashlib
import json
from argparse import Namespace
from pathlib import Path

import pytest

from registry_tools import add_entry as ae
from registry_tools.add_entry import DownloadError, stream_download, unpack_for
from registry_tools.mirror import HF_DATASET_REPO
from registry_tools.model import load_registry, validate

FIXTURE = Path(__file__).parent / "fixtures" / "zenodo_record.json"

# Deterministic fake bytes for every file in the recorded fixture.
CONTENTS = {
    "figure.png": b"\x89PNG\r\n\x1a\n" + b"f" * 4096,
    "source.zip": b"PK\x03\x04" + b"z" * 2048,
    "bib.bib": b"@article{x}\n",
    "myst.yml": b"project:\n  title: x\n",
    "publication-provenance.json": b"{}\n",
    "paper.pdf": b"%PDF-1.4" + b"p" * 1024,
}


def record_payload(name: str = "zenodo_record.json") -> dict:
    data = json.loads((FIXTURE.parent / name).read_text())
    for f in data["files"]:
        f["checksum"] = "md5:" + hashlib.md5(CONTENTS[f["key"]]).hexdigest()
        f["size"] = len(CONTENTS[f["key"]])
    return data


class FakeResponse:
    def __init__(self, payload=None, data: bytes = b""):
        self._payload = payload
        self._data = data

    def json(self):
        return self._payload

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size=None):
        size = chunk_size or len(self._data) or 1
        for i in range(0, len(self._data), size):
            yield self._data[i : i + size]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FakeSession:
    """Serves the recorded record JSON and file bytes, nothing else."""

    def __init__(self, record: dict):
        self.record = record
        self.file_urls = []

    def get(self, url, **kwargs):
        if "/api/records/" in url:
            return FakeResponse(payload=self.record)
        key = url.rsplit("/", 1)[-1].split("?")[0]
        self.file_urls.append(url)
        return FakeResponse(data=CONTENTS[key])


class FakeMirror:
    instances: list["FakeMirror"] = []

    def __init__(self, repo_id: str = HF_DATASET_REPO, token: str | None = None):
        self.repo_id = repo_id
        self.token = token
        self.uploads = []
        FakeMirror.instances.append(self)

    def upload(self, local_path: Path, path_in_repo: str) -> str:
        self.uploads.append((str(local_path), path_in_repo))
        return "commit-oid-1"


class NoBufferSession:
    """Session whose response blows up if anything reads .content/.text."""

    def get(self, url, **kwargs):
        return NoBufferResponse(data=CONTENTS["paper.pdf"])


class NoBufferResponse(FakeResponse):
    @property
    def content(self):
        raise AssertionError("stream_download read .content")

    @property
    def text(self):
        raise AssertionError("stream_download read .text")


@pytest.fixture
def fake_mirror(monkeypatch):
    FakeMirror.instances = []
    monkeypatch.setattr(ae, "Mirror", FakeMirror)
    monkeypatch.setenv("HF_TOKEN", "hf-test-token")
    return FakeMirror


@pytest.fixture
def repo(tmp_path, monkeypatch):
    reg = tmp_path / "registry.yaml"
    reg.write_text("schema_version: 1\nfiles: {}\n")
    monkeypatch.chdir(tmp_path)
    return reg


def _argv(**overrides) -> Namespace:
    ns = Namespace(record=21364415, prefix="cn/w1d2", files=None, used_by=None, no_mirror=False)
    for k, v in overrides.items():
        setattr(ns, k, v)
    return ns


# --- stream_download ---------------------------------------------------------


def test_stream_download_md5_and_sha256(tmp_path):
    data = CONTENTS["paper.pdf"]
    dest = tmp_path / "out.bin"
    session = FakeSession(record_payload())
    sha = stream_download(
        "https://example.test/paper.pdf", dest, hashlib.md5(data).hexdigest(), session=session
    )
    assert sha == hashlib.sha256(data).hexdigest()
    assert dest.read_bytes() == data

    with pytest.raises(DownloadError, match="md5"):
        stream_download(
            "https://example.test/paper.pdf", dest, "0" * 32, session=session
        )


def test_stream_download_is_chunked(tmp_path):
    data = CONTENTS["paper.pdf"]
    dest = tmp_path / "out.bin"
    sha = stream_download("https://example.test/paper.pdf", dest,
                          hashlib.md5(data).hexdigest(), session=NoBufferSession())
    assert sha == hashlib.sha256(data).hexdigest()


def test_stream_download_md5_mismatch_raises(tmp_path):
    with pytest.raises(DownloadError):
        stream_download("https://example.test/paper.pdf", tmp_path / "o.bin",
                        "0" * 32, session=FakeSession(record_payload()))


# --- unpack_for --------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("x.zip", "zip"),
        ("x.tar", "tar"),
        ("x.tar.gz", "tar"),
        ("x.tgz", "tar"),
        ("x.npz", "none"),
        ("x.pdf", "none"),
    ],
)
def test_unpack_for(name, expected):
    assert unpack_for(name) == expected


# --- add-entry end to end (offline) ------------------------------------------


def test_add_entry_writes_valid_entries(repo, fake_mirror):
    session = FakeSession(record_payload())
    code = ae.cmd_add_entry(_argv(), session=session)
    assert code == 0

    registry = load_registry(repo)
    problems = validate(registry)
    assert problems == []

    entry = registry.files["cn/w1d2/figure.png"]
    assert entry["sha256"] == hashlib.sha256(CONTENTS["figure.png"]).hexdigest()
    assert entry["urls"] == [
        "https://zenodo.org/records/21364415/files/figure.png?download=1",
        f"https://huggingface.co/datasets/{HF_DATASET_REPO}/resolve/commit-oid-1/cn/w1d2/figure.png",
    ]
    assert entry["doi"] == "10.5281/zenodo.21364415"
    assert entry["licence"] == "CC-BY-4.0"
    assert entry["unpack"] == "none"
    assert entry["status"] == "active"
    assert registry.files["cn/w1d2/source.zip"]["unpack"] == "zip"


def test_add_entry_files_flag_filters(repo, fake_mirror, capsys):
    session = FakeSession(record_payload())
    code = ae.cmd_add_entry(_argv(files=["figure.png"]), session=session)
    assert code == 0
    registry = load_registry(repo)
    assert list(registry.files) == ["cn/w1d2/figure.png"]


def test_add_entry_missing_file_fails(repo, fake_mirror, capsys):
    session = FakeSession(record_payload())
    code = ae.cmd_add_entry(_argv(files=["nope.npz"]), session=session)
    assert code == 1
    assert "nope.npz" in capsys.readouterr().out
    assert list(load_registry(repo).files) == []  # nothing written


def test_add_entry_uploads_nothing_when_batch_has_problems(repo, fake_mirror):
    session = FakeSession(record_payload())
    code = ae.cmd_add_entry(_argv(files=["figure.png", "nope.npz"]), session=session)
    assert code == 1
    assert all(m.uploads == [] for m in FakeMirror.instances)


def test_add_entry_idempotent(repo, fake_mirror):
    session = FakeSession(record_payload())
    assert ae.cmd_add_entry(_argv(files=["figure.png"]), session=session) == 0
    before = repo.read_bytes()
    out = _run_capture(_argv(files=["figure.png"]), session=session)
    assert repo.read_bytes() == before
    assert "unchanged" in out


def test_add_entry_replaces_changed_sha(repo, fake_mirror, monkeypatch):
    session = FakeSession(record_payload())
    assert ae.cmd_add_entry(
        _argv(files=["figure.png"], used_by=["W1D2_Tutorial1"]), session=session
    ) == 0
    old_sha = load_registry(repo).files["cn/w1d2/figure.png"]["sha256"]

    # new bytes for the same file name
    monkeypatch.setitem(CONTENTS, "figure.png", b"\x89PNG\r\n\x1a\n" + b"g" * 8192)
    session2 = FakeSession(record_payload())
    out = _run_capture(_argv(files=["figure.png"], used_by=["W1D2_Tutorial1"]), session=session2)

    entry = load_registry(repo).files["cn/w1d2/figure.png"]
    new_sha = hashlib.sha256(CONTENTS["figure.png"]).hexdigest()
    assert entry["sha256"] == new_sha != old_sha
    assert entry["used_by"] == ["W1D2_Tutorial1"]  # kept
    assert entry["status"] == "active"
    assert old_sha[:12] in out and new_sha[:12] in out

    # deprecated + new sha -> back to active
    reg = load_registry(repo)
    reg.files["cn/w1d2/figure.png"]["status"] = "deprecated"
    from registry_tools.model import save_registry

    save_registry(reg, repo)
    monkeypatch.setitem(CONTENTS, "figure.png", b"\x89PNG\r\n\x1a\n" + b"h" * 4096)
    session3 = FakeSession(record_payload())
    assert ae.cmd_add_entry(_argv(files=["figure.png"]), session=session3) == 0
    entry = load_registry(repo).files["cn/w1d2/figure.png"]
    assert entry["status"] == "active"


def test_add_entry_no_mirror(repo, monkeypatch):
    monkeypatch.delenv("HF_TOKEN", raising=False)

    class Boom:
        def __init__(self, *a, **k):
            raise AssertionError("Mirror constructed with --no-mirror")

    monkeypatch.setattr(ae, "Mirror", Boom)
    session = FakeSession(record_payload())
    code = ae.cmd_add_entry(_argv(files=["figure.png"], no_mirror=True), session=session)
    assert code == 0
    entry = load_registry(repo).files["cn/w1d2/figure.png"]
    assert entry["urls"] == ["https://zenodo.org/records/21364415/files/figure.png?download=1"]


def test_add_entry_requires_token_for_mirror(repo, fake_mirror, monkeypatch, capsys):
    monkeypatch.delenv("HF_TOKEN", raising=False)
    session = FakeSession(record_payload())
    code = ae.cmd_add_entry(_argv(files=["figure.png"]), session=session)
    assert code == 1
    assert "HF_TOKEN" in capsys.readouterr().out


def test_add_entry_warns_community(repo, fake_mirror, capsys):
    session = FakeSession(record_payload())  # fixture community: neuromatch
    code = ae.cmd_add_entry(_argv(files=["figure.png"]), session=session)
    assert code == 0
    out = capsys.readouterr().out
    assert "neuromatchacademy" in out  # warning names the expected community
    assert "warning" in out.lower()


def test_add_entry_unpublished_fails(repo, fake_mirror, capsys):
    session = FakeSession(record_payload("zenodo_record_unpublished.json"))
    code = ae.cmd_add_entry(_argv(), session=session)
    assert code == 1
    assert "not published" in capsys.readouterr().out


def test_add_entry_prints_next_steps(repo, fake_mirror, capsys):
    session = FakeSession(record_payload())
    code = ae.cmd_add_entry(_argv(files=["figure.png"]), session=session)
    assert code == 0
    out = capsys.readouterr().out
    assert "Next steps" in out
    assert "git push" in out and "gh pr create" in out
    assert validate(load_registry(repo)) == []


def test_add_entry_used_by(repo, fake_mirror):
    session = FakeSession(record_payload())
    code = ae.cmd_add_entry(_argv(files=["figure.png"], used_by=["W1D2_Tutorial1", "W1D2_Tutorial2"]),
                            session=session)
    assert code == 0
    entry = load_registry(repo).files["cn/w1d2/figure.png"]
    assert entry["used_by"] == ["W1D2_Tutorial1", "W1D2_Tutorial2"]


def _run_capture(argv, session) -> str:
    import io
    from contextlib import redirect_stdout

    buf = io.StringIO()
    with redirect_stdout(buf):
        ae.cmd_add_entry(argv, session=session)
    return buf.getvalue()
