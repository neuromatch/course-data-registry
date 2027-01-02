"""`registry publish` tests: fake Mirror, no network."""

from argparse import Namespace
from pathlib import Path

import pytest

from registry_tools import cli
from registry_tools.mirror import HF_DATASET_REPO

VALID_REGISTRY = """\
schema_version: 1
files:
  cn/w1d2/example_spikes.npz:
    sha256: 3f5a9c0000000000000000000000000000000000000000000000000000000000
    urls:
      - https://zenodo.org/records/1/files/example_spikes.npz?download=1
    licence: CC-BY-4.0
    status: active
"""


class FakeMirror:
    instances: list["FakeMirror"] = []

    def __init__(self, repo_id: str = HF_DATASET_REPO, token: str | None = None):
        self.repo_id = repo_id
        self.token = token
        self.uploads = []
        self.tags = ["2026.1"]
        self.created = []
        FakeMirror.instances.append(self)

    def upload(self, local_path: Path, path_in_repo: str) -> str:
        self.uploads.append((str(local_path), path_in_repo))
        return "commit-oid-9"

    def list_tags(self) -> list[str]:
        return list(self.tags)

    def create_tag(self, tag: str, revision: str) -> None:
        self.created.append((tag, revision))


@pytest.fixture
def fake_mirror(monkeypatch):
    FakeMirror.instances = []
    monkeypatch.setattr(cli, "Mirror", FakeMirror)
    monkeypatch.setattr(cli, "MirrorError", Exception)
    return FakeMirror


@pytest.fixture
def repo(tmp_path, monkeypatch):
    (tmp_path / "registry.yaml").write_text(VALID_REGISTRY)
    monkeypatch.chdir(tmp_path)
    return tmp_path / "registry.yaml"


def test_dry_run_no_token(repo, fake_mirror, monkeypatch, capsys):
    monkeypatch.delenv("HF_TOKEN", raising=False)
    code = cli.cmd_publish(Namespace(tag="2027.1", dry_run=True))
    assert code == 0
    out = capsys.readouterr().out
    assert "registry.yaml" in out and "2027.1" in out
    assert fake_mirror.instances == []  # no Mirror constructed at all


def test_publish_uploads_and_tags(repo, fake_mirror, monkeypatch, capsys):
    monkeypatch.setenv("HF_TOKEN", "hf-test-token")
    code = cli.cmd_publish(Namespace(tag="2027.1", dry_run=False))
    assert code == 0
    api = fake_mirror.instances[0]
    assert api.token == "hf-test-token"
    assert len(api.uploads) == 1
    assert Path(api.uploads[0][0]).name == "registry.yaml"
    assert api.uploads[0][1] == "registry.yaml"  # dataset root
    assert api.created == [("2027.1", "commit-oid-9")]


def test_existing_tag_fails(repo, fake_mirror, monkeypatch, capsys):
    monkeypatch.setenv("HF_TOKEN", "hf-test-token")
    code = cli.cmd_publish(Namespace(tag="2026.1", dry_run=False))
    assert code == 1
    assert "2026.1" in capsys.readouterr().out
    assert fake_mirror.instances[0].uploads == []  # failed before uploading


def test_bad_tag_name_fails(repo, fake_mirror, monkeypatch, capsys):
    monkeypatch.setenv("HF_TOKEN", "hf-test-token")
    code = cli.cmd_publish(Namespace(tag="2027-1", dry_run=False))
    assert code == 1
    assert fake_mirror.instances == []  # rejected before any Mirror work


def test_invalid_registry_fails_before_upload(repo, fake_mirror, monkeypatch, capsys):
    monkeypatch.setenv("HF_TOKEN", "hf-test-token")
    repo.write_text(VALID_REGISTRY.replace("    licence: CC-BY-4.0\n", ""))
    code = cli.cmd_publish(Namespace(tag="2027.1", dry_run=False))
    assert code == 1
    assert fake_mirror.instances == []
