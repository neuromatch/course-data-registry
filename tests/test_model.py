"""model.py: load, validate, sort and save registry.yaml."""

import subprocess
import textwrap
from pathlib import Path

import pytest

from registry_tools.model import (
    SUPPORTED_SCHEMA_VERSION,
    Problem,
    Registry,
    RegistryLoadError,
    changed_keys,
    load_registry,
    save_registry,
    validate,
)

SHA = "3f5a9c" + "0" * 58  # 64 lowercase hex chars

VALID = textwrap.dedent(f"""\
    schema_version: 1
    files:
      cn/w1d2/example_spikes.npz:
        sha256: {SHA}
        urls:
          - https://zenodo.org/records/1234567/files/example_spikes.npz?download=1
        doi: 10.5281/zenodo.1234567
        licence: CC-BY-4.0
        used_by: [W1D2_Tutorial1]
        status: active
    """)

SECOND = f"""\
  cn/w1d3/tutorial1.pdf:
    sha256: {"a1" + "b" * 62}
    urls:
      - https://zenodo.org/records/7654321/files/tutorial1.pdf?download=1
    licence: CC-BY-4.0
    status: active
"""

TWO_ENTRIES = VALID + "\n" + SECOND


def problems_for(text: str) -> list[Problem]:
    return validate(Registry.from_string(text))


def test_valid_registry_no_problems():
    assert problems_for(VALID) == []
    assert problems_for(TWO_ENTRIES) == []


def test_validate_empty_file_reports_problem():
    problems = problems_for("")
    assert problems
    assert all(isinstance(p, Problem) for p in problems)


def test_schema_version_two_rejected():
    problems = problems_for(VALID.replace("schema_version: 1", "schema_version: 2"))
    assert len(problems) == 1
    assert problems[0].key == "schema_version"
    assert str(SUPPORTED_SCHEMA_VERSION) in problems[0].message


def test_unsorted_keys_fail():
    unsorted = textwrap.dedent(f"""\
        schema_version: 1
        files:
          cn/w1d3/zzz.npz:
            sha256: {SHA}
            urls:
              - https://zenodo.org/records/1/files/zzz.npz?download=1
            status: active
          cn/w1d2/aaa.npz:
            sha256: {SHA}
            urls:
              - https://zenodo.org/records/1/files/aaa.npz?download=1
            status: active
        """)
    problems = problems_for(unsorted)
    assert problems
    assert any("sorted" in p.message for p in problems)


def test_duplicate_key_fails(tmp_path: Path):
    reg = tmp_path / "registry.yaml"
    reg.write_text(VALID + f"""\
  cn/w1d2/example_spikes.npz:
    sha256: {"c" * 64}
    urls:
      - https://zenodo.org/records/2/files/example_spikes.npz?download=1
    licence: CC-BY-4.0
    status: active
""")
    # the two entries now share the key cn/w1d2/example_spikes.npz
    with pytest.raises(RegistryLoadError):
        load_registry(reg)


def test_active_without_licence_fails():
    no_licence = VALID.replace("    licence: CC-BY-4.0\n", "")
    problems = problems_for(no_licence)
    assert any(p.key == "cn/w1d2/example_spikes.npz" and "licence" in p.message for p in problems)


def test_deprecated_without_licence_ok():
    deprecated = VALID.replace("status: active", "status: deprecated").replace(
        "    licence: CC-BY-4.0\n", "")
    assert problems_for(deprecated) == []


@pytest.mark.parametrize(
    "sha",
    [
        "3" * 63,  # 63 chars
        "3" * 64 + "F",  # uppercase
        "g" + "0" * 63,  # not hex
    ],
)
def test_bad_sha256_fails(sha: str):
    problems = problems_for(VALID.replace(SHA, sha))
    assert any(p.key == "cn/w1d2/example_spikes.npz" for p in problems)


@pytest.mark.parametrize(
    "key",
    [
        "CN/w1d2/x.npz",  # uppercase course
        "cn/W1/x.npz",  # uppercase section
        "cn/w1d2/x npz.npz",  # space in file name
        "cnw1d2x",  # not course/section/file
    ],
)
def test_bad_key_pattern_fails(key: str):
    bad = VALID.replace("cn/w1d2/example_spikes.npz", key)
    assert problems_for(bad)


@pytest.mark.parametrize("key", ["cn/projects/x.npz", "cn/w1d2/example_spikes.npz"])
def test_good_key_patterns_pass(key: str):
    good = VALID.replace("cn/w1d2/example_spikes.npz", key)
    assert problems_for(good) == []


def test_duplicate_url_fails():
    url = "https://zenodo.org/records/1234567/files/example_spikes.npz?download=1"
    dup = VALID.replace(
        f"      - {url}\n", f"      - {url}\n      - {url}\n")
    problems = problems_for(dup)
    assert any(p.key == "cn/w1d2/example_spikes.npz" for p in problems)


def test_http_url_fails():
    http = VALID.replace("https://zenodo", "http://zenodo")
    assert problems_for(http)


def test_bad_unpack_fails():
    problems = problems_for(VALID.replace("status: active", "unpack: rar\n    status: active"))
    assert problems


def test_bad_status_fails():
    assert problems_for(VALID.replace("status: active", "status: archived"))


def test_missing_sha256_fails():
    problems = problems_for(VALID.replace(f"    sha256: {SHA}\n", ""))
    assert problems


def test_missing_urls_fails():
    problems = problems_for(VALID.replace(
        "    urls:\n      - https://zenodo.org/records/1234567/files/example_spikes.npz?download=1\n",
        ""))
    assert problems


def test_save_sorts_and_preserves_bytes(tmp_path: Path):
    text = textwrap.dedent(f"""\
        # Neuromatch course data registry
        schema_version: 1
        files:
          cn/w1d3/zzz.npz:  # keep this one untouched
            sha256: "{SHA}"  # quoted on purpose
            urls:
              - 'https://zenodo.org/records/1/files/zzz.npz?download=1'
            licence: CC-BY-4.0
            status: active
          cn/w1d2/aaa.npz:
            sha256: {SHA}
            urls:
              - https://zenodo.org/records/1/files/aaa.npz?download=1
            licence: CC-BY-4.0
            status: active
        """)
    reg = tmp_path / "registry.yaml"
    reg.write_text(text)
    registry = load_registry(reg)
    save_registry(registry)

    saved = reg.read_text()
    keys = [line.split(":")[0].strip() for line in saved.splitlines()
            if line.startswith("  cn/")]
    assert keys == sorted(keys), "files keys must be sorted after save"
    # the untouched entry keeps its comment, quoting and layout byte-for-byte
    for fragment in ("# keep this one untouched", '"%s"  # quoted on purpose' % SHA,
                     "'https://zenodo.org/records/1/files/zzz.npz?download=1'"):
        assert fragment in saved


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True,
                   capture_output=True, env={
                       **dict(__import__("os").environ),
                       "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
                   })


def test_changed_keys(tmp_path: Path):
    repo = tmp_path
    reg = repo / "registry.yaml"
    reg.write_text(VALID)
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "v1")

    # change entry one (new sha) and add a second entry
    reg.write_text(VALID.replace(SHA, "c" * 64) + "\n" + SECOND)
    changed = changed_keys("HEAD", reg)
    assert changed == {"cn/w1d2/example_spikes.npz", "cn/w1d3/tutorial1.pdf"}

def test_changed_keys_missing_base_treats_all_as_changed(tmp_path: Path):
    repo = tmp_path
    (repo / "README.md").write_text("no registry here\n")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "init")
    reg = repo / "registry.yaml"
    reg.write_text(TWO_ENTRIES)
    assert changed_keys("HEAD", reg) == {"cn/w1d2/example_spikes.npz",
                                         "cn/w1d3/tutorial1.pdf"}
