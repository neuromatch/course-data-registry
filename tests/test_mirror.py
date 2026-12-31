"""mirror.py: the Hugging Face dataset seam (mocked in tests, no network)."""

from types import SimpleNamespace

import pytest

from registry_tools import mirror as mirror_mod
from registry_tools.mirror import HF_DATASET_REPO, Mirror, MirrorError


class FakeTag:
    def __init__(self, tag):
        self.tag = tag


class FakeHfApi:
    """Stands in for huggingface_hub.HfApi; records every call."""

    instances: list["FakeHfApi"] = []

    def __init__(self, token=None):
        self.token = token
        self.uploads = []
        self.tags = [FakeTag("2026.1")]
        self.created_tags = []
        FakeHfApi.instances.append(self)

    def upload_file(self, **kwargs):
        self.uploads.append(kwargs)
        return SimpleNamespace(oid="deadbeef1234")

    def list_tags(self, repo_id, repo_type=None, **kwargs):
        return list(self.tags)

    def create_tag(self, repo_id, tag=None, revision=None, repo_type=None, **kwargs):
        self.created_tags.append((tag, revision, repo_id))
        return SimpleNamespace(oid="deadbeef1234")


@pytest.fixture
def fake_api(monkeypatch):
    FakeHfApi.instances = []
    monkeypatch.setattr(mirror_mod, "HfApi", FakeHfApi)
    return FakeHfApi


def test_upload_returns_commit_oid(tmp_path, fake_api):
    local = tmp_path / "x.npz"
    local.write_bytes(b"data")
    mirror = Mirror(repo_id="neuromatch/course-data")
    assert mirror.upload(local, "cn/w1d2/x.npz") == "deadbeef1234"

    api = fake_api.instances[0]
    assert len(api.uploads) == 1
    call = api.uploads[0]
    assert call["repo_type"] == "dataset"
    assert call["path_in_repo"] == "cn/w1d2/x.npz"
    assert call["repo_id"] == "neuromatch/course-data"
    assert call["path_or_fileobj"] == str(local)


def test_upload_uses_token(tmp_path, fake_api):
    local = tmp_path / "x.npz"
    local.write_bytes(b"data")
    Mirror(repo_id="o/course-data", token="hf-secret").upload(local, "x.npz")
    assert fake_api.instances[0].token == "hf-secret"


def test_default_repo_id():
    assert HF_DATASET_REPO == "neuromatch/course-data"


def test_list_tags_and_create_tag(fake_api):
    mirror = Mirror()
    assert mirror.list_tags() == ["2026.1"]

    mirror.create_tag("2027.1", revision="deadbeef1234")
    assert fake_api.instances[0].created_tags == [("2027.1", "deadbeef1234", HF_DATASET_REPO)]

    with pytest.raises(MirrorError, match="2026.1"):
        mirror.create_tag("2026.1", revision="deadbeef1234")
    assert len(fake_api.instances[0].created_tags) == 1  # the duplicate never reached the API
