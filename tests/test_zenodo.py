"""zenodo.py: read a published record from Zenodo's public API."""

import json
from pathlib import Path

import pytest
import requests

from registry_tools.zenodo import ZenodoError, fetch_record, spdx_license

FIXTURE = Path(__file__).parent / "fixtures" / "zenodo_record.json"
UNPUBLISHED = Path(__file__).parent / "fixtures" / "zenodo_record_unpublished.json"


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code}")


class FakeSession:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code
        self.urls = []

    def get(self, url, **kwargs):
        self.urls.append(url)
        return FakeResponse(self.payload, self.status_code)


def _session(name: str) -> FakeSession:
    return FakeSession(json.loads((FIXTURE.parent / name).read_text()))


def test_parses_record():
    record = fetch_record(21364415, session=_session("zenodo_record.json"))
    assert record.recid == 21364415
    assert record.doi == "10.5281/zenodo.21364415"
    assert record.published is True
    assert record.license_id == "cc-by-4.0"
    assert record.title
    keys = [f.key for f in record.files]
    assert "figure.png" in keys
    figure = record.file("figure.png")
    assert figure.md5 == "656b3bcfda9eaffabf2bb71e67e463ec"
    assert figure.size > 0


def test_download_url_format():
    record = fetch_record(21364415, session=_session("zenodo_record.json"))
    figure = record.file("figure.png")
    assert figure.download_url == (
        "https://zenodo.org/records/21364415/files/figure.png?download=1"
    )


def test_file_lookup():
    record = fetch_record(21364415, session=_session("zenodo_record.json"))
    assert record.file("figure.png") is not None
    assert record.file("nope.npz") is None


def test_unpublished_raises():
    session = _session("zenodo_record_unpublished.json")
    with pytest.raises(ZenodoError, match="not published"):
        fetch_record(21364415, session=session)


def test_community_check():
    record = fetch_record(21364415, session=_session("zenodo_record.json"))
    assert record.in_community("neuromatch") is True
    assert record.in_community("neuromatchacademy") is False


def test_spdx_license():
    assert spdx_license("cc-by-4.0") == "CC-BY-4.0"
    assert spdx_license("mit") == "MIT"
    assert spdx_license("apache-2.0") == "APACHE-2.0"


def test_http_error_raises():
    session = FakeSession({"message": "nope"}, status_code=404)
    with pytest.raises(ZenodoError):
        fetch_record(999, session=session)
