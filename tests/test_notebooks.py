"""`registry check-notebooks` tests: fetch("...") names vs the registry."""

import subprocess
from argparse import Namespace
from pathlib import Path

from registry_tools.notebooks import find_fetch_calls

FIXTURES = Path(__file__).parent / "fixtures"

REGISTRY_WITH = """\
schema_version: 1
files:
  cn/w1d2/example_spikes.npz:
    sha256: {sha}
    urls:
      - https://zenodo.org/records/1/files/example_spikes.npz?download=1
    licence: CC-BY-4.0
    status: active
"""

SHA = "3f5a9c" + "0" * 58


def _registry(tmp_path: Path, extra: dict[str, str] | None = None,
              status: str = "active") -> Path:
    text = REGISTRY_WITH.format(sha=SHA)
    if status == "deprecated":
        text = text.replace("status: active", "status: deprecated")
    for name in extra or {}:
        text += (
            f"  {name}:\n"
            f"    sha256: {SHA}\n"
            f"    urls:\n"
            f"      - https://zenodo.org/records/1/files/x\n"
            f"    licence: CC-BY-4.0\n"
            f"    status: active\n"
        )
    path = tmp_path / "registry.yaml"
    path.write_text(text)
    return path


# --- find_fetch_calls -----------------------------------------------------------


def test_finds_literal_calls():
    calls = find_fetch_calls(FIXTURES / "notebook.ipynb")
    literals = [c for c in calls if c.literal]
    nonlit = [c for c in calls if not c.literal]
    assert [c.name for c in literals] == [
        "cn/w1d2/example_spikes.npz",
        "cn/w1d3/tutorial1.pdf",
        "cn/w1d2/example_spikes.npz",
    ]
    assert len(nonlit) == 1
    assert nonlit[0].name is None
    # markdown cell is ignored; code cells are located by index
    assert all("cell" in c.location for c in calls)
    assert any(c.location.endswith(":cell1") for c in calls)


def test_finds_calls_in_py():
    calls = find_fetch_calls(FIXTURES / "helper.py")
    assert len(calls) == 1
    assert calls[0].literal and calls[0].name == "cn/w1d2/example_spikes.npz"
    assert str(FIXTURES / "helper.py") in calls[0].location


# --- cmd_check_notebooks ---------------------------------------------------------


def test_missing_name_fails(tmp_path, capsys):
    from registry_tools.notebooks import cmd_check_notebooks

    reg = _registry(tmp_path)  # only example_spikes.npz
    code = cmd_check_notebooks(Namespace(paths=[FIXTURES / "notebook.ipynb"],
                                         registry=str(reg)))
    out = capsys.readouterr().out
    assert code == 1
    assert "cn/w1d3/tutorial1.pdf" in out
    assert "cell" in out  # the problem line carries a location


def test_deprecated_name_warns(tmp_path, capsys):
    from registry_tools.notebooks import cmd_check_notebooks

    reg = _registry(tmp_path, extra={"cn/w1d3/tutorial1.pdf": ""},
                    status="active")
    # make the spikes entry deprecated but keep tutorial1 active
    text = reg.read_text().replace(
        "    status: active\n", "    status: deprecated\n", 1
    )
    reg.write_text(text)
    code = cmd_check_notebooks(Namespace(paths=[FIXTURES / "notebook.ipynb"],
                                         registry=str(reg)))
    out = capsys.readouterr().out
    assert code == 0
    assert "deprecated" in out
    assert "cn/w1d2/example_spikes.npz" in out


def test_nonliteral_warns(tmp_path, capsys):
    from registry_tools.notebooks import cmd_check_notebooks

    reg = _registry(tmp_path, extra={"cn/w1d3/tutorial1.pdf": ""})
    code = cmd_check_notebooks(Namespace(paths=[FIXTURES / "notebook.ipynb"],
                                         registry=str(reg)))
    out = capsys.readouterr().out
    assert code == 0
    assert "not a literal" in out


def test_registry_from_url(tmp_path, capsys):
    from registry_tools import notebooks as nb

    class FakeResponse:
        text = REGISTRY_WITH.format(sha=SHA) + """\
  cn/w1d3/tutorial1.pdf:
    sha256: %s
    urls:
      - https://zenodo.org/records/1/files/x
    licence: CC-BY-4.0
    status: active
""" % SHA

        def raise_for_status(self):
            pass

    class FakeSession:
        def get(self, url, **kwargs):
            assert url.startswith("https://")
            return FakeResponse()

    code = nb.cmd_check_notebooks(
        Namespace(paths=[FIXTURES / "notebook.ipynb"],
                  registry="https://example.test/registry.yaml"),
        session=FakeSession(),
    )
    assert code == 0


def test_registry_from_git_ref(tmp_path, monkeypatch, capsys):
    from registry_tools.notebooks import cmd_check_notebooks

    reg = _registry(tmp_path)
    nb_file = tmp_path / "nb.py"
    nb_file.write_text('fetch("cn/w1d2/example_spikes.npz")\n')

    env = {
        **__import__("os").environ,
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
    }
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True, capture_output=True, env=env)
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True, capture_output=True, env=env)
    subprocess.run(["git", "commit", "-qm", "v1"], cwd=tmp_path, check=True,
                   capture_output=True, env=env)
    # working-tree registry now disagrees with HEAD
    reg.write_text("schema_version: 1\nfiles: {}\n")
    monkeypatch.chdir(tmp_path)

    code = cmd_check_notebooks(Namespace(paths=[nb_file], registry="HEAD"))
    assert code == 0  # HEAD still has the entry


def test_unknown_registry_ref_fails(tmp_path, monkeypatch, capsys):
    from registry_tools.notebooks import cmd_check_notebooks

    monkeypatch.chdir(tmp_path)
    code = cmd_check_notebooks(Namespace(paths=[FIXTURES / "helper.py"], registry="v9.9"))
    out = capsys.readouterr().out
    assert code == 1
    assert "v9.9" in out
    assert "Traceback" not in out


def test_directory_scan(tmp_path, capsys):
    from registry_tools.notebooks import cmd_check_notebooks

    reg = _registry(tmp_path, extra={"cn/w1d3/tutorial1.pdf": ""})
    code = cmd_check_notebooks(Namespace(paths=[FIXTURES], registry=str(reg)))
    assert code == 0  # both fixture files are covered by this registry


def test_magics_are_ignored_and_unparseable_cells_warn(tmp_path, capsys):
    import json

    from registry_tools.notebooks import find_fetch_calls

    nb = {"cells": [
        {"cell_type": "code", "source": ["%matplotlib inline\n", "fetch('a/b/c.npz')\n"]},
        {"cell_type": "code", "source": "def broken(:\n"},
    ]}
    path = tmp_path / "n.ipynb"
    path.write_text(json.dumps(nb))
    calls = find_fetch_calls(path)
    assert [c.name for c in calls if c.literal] == ["a/b/c.npz"]
    assert any(c.unparsed for c in calls)
