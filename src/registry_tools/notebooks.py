"""`registry check-notebooks`: verify fetch("...") names against the registry.

Notebooks are parsed without nbformat: JSON per .ipynb, `ast` per code cell
and per .py file. A call counts when its function is `fetch(...)` or
`nma_data.fetch(...)`; the first argument decides literal vs. not.
"""

import ast
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

import requests

from registry_tools.model import Registry, RegistryLoadError


@dataclass
class FetchCall:
    """One fetch() call found in a notebook or module."""

    name: str | None
    literal: bool
    location: str
    unparsed: bool = False


def _is_fetch_call(node: ast.Call) -> bool:
    func = node.func
    if isinstance(func, ast.Name) and func.id == "fetch":
        return True
    return (
        isinstance(func, ast.Attribute)
        and func.attr == "fetch"
        and isinstance(func.value, ast.Name)
        and func.value.id == "nma_data"
    )


def _calls_in_source(source: str, location_for) -> list[FetchCall]:
    calls: list[FetchCall] = []
    if source.lstrip().startswith("%%"):
        return calls  # cell magic (%%bash, %%html...): not Python
    # IPython magics (%matplotlib, !pip, ?x) aren't Python: blank those lines.
    source = "\n".join(
        "" if line.lstrip().startswith(("%", "!", "?")) else line
        for line in source.splitlines()
    )
    try:
        tree = ast.parse(source)
    except SyntaxError:
        calls.append(FetchCall(None, False, location_for(None), unparsed=True))
        return calls
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _is_fetch_call(node) and node.args:
            arg = node.args[0]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                calls.append(FetchCall(arg.value, True, location_for(node)))
            else:
                calls.append(FetchCall(None, False, location_for(node)))
    return calls


def find_fetch_calls(path: Path) -> list[FetchCall]:
    """All fetch() calls in an .ipynb (by cell) or .py file (by line)."""
    path = Path(path)
    if path.suffix == ".ipynb":
        notebook = json.loads(path.read_text(encoding="utf-8"))
        calls: list[FetchCall] = []
        for index, cell in enumerate(notebook.get("cells", [])):
            if cell.get("cell_type") != "code":
                continue
            source = cell.get("source", "")
            if isinstance(source, list):
                source = "".join(source)
            calls.extend(_calls_in_source(source, lambda node, i=index: f"{path}:cell{i}"))
        return calls
    return _calls_in_source(path.read_text(encoding="utf-8"),
                            lambda node: f"{path}:{node.lineno if node else 1}")


def fetch_registry_text(ref: str, session: requests.Session | None = None) -> str:
    """Registry text from a file path, a git ref, or an https URL."""
    if ref.startswith(("http://", "https://")):
        sess = session or requests.Session()
        response = sess.get(ref, timeout=30)
        response.raise_for_status()
        return response.text
    path = Path(ref)
    if path.is_file():
        return path.read_text(encoding="utf-8")
    run = subprocess.run(["git", "show", f"{ref}:registry.yaml"],
                         capture_output=True, text=True)
    if run.returncode != 0:
        raise RegistryLoadError(f"cannot read registry.yaml at {ref}: {run.stderr.strip()}")
    return run.stdout


def cmd_check_notebooks(argv, session: requests.Session | None = None) -> int:
    """Check fetch("...") names in notebooks against the registry."""
    try:
        registry = Registry.from_string(fetch_registry_text(argv.registry, session=session))
    except RegistryLoadError as exc:
        print(exc)
        return 1
    except requests.RequestException as exc:
        print(f"{argv.registry}: {exc}")
        return 1

    files: list[Path] = []
    for raw in argv.paths or ["."]:
        path = Path(raw)
        if path.is_dir():
            files.extend(sorted(path.glob("**/*.ipynb")))
            files.extend(sorted(path.glob("**/*.py")))
        elif path.is_file():
            files.append(path)
        else:
            print(f"{path}: not found")
            return 1

    failed = False
    for file in files:
        for call in find_fetch_calls(file):
            if call.unparsed:
                print(f"warning: {call.location}: cell could not be parsed; fetch() calls not checked")
                continue
            if not call.literal:
                print(f"warning: {call.location}: fetch() argument is not a literal")
                continue
            entry = registry.files.get(call.name)
            if entry is None:
                print(f"{call.name}: not in registry ({call.location})")
                failed = True
            elif entry.get("status") == "deprecated":
                print(f"warning: {call.name}: deprecated ({call.location})")
    return 1 if failed else 0
