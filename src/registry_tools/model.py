"""Load, validate, sort and save registry.yaml.

The registry format is fixed by SPEC.md's shared contract. Loading uses
ruamel.yaml's round-trip mode so saving leaves untouched entries
byte-for-byte unchanged; duplicate keys raise instead of silently keeping
the last one.
"""

import json
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap
from ruamel.yaml.constructor import RoundTripConstructor
from ruamel.yaml.error import YAMLError

SUPPORTED_SCHEMA_VERSION = 1

_SCHEMA_PATH = Path(__file__).resolve().parent / "registry.schema.json"
if not _SCHEMA_PATH.exists():  # running from a source checkout
    _SCHEMA_PATH = Path(__file__).resolve().parents[2] / "schema" / "registry.schema.json"


@dataclass(frozen=True)
class Problem:
    """One validation problem, naming the entry key (or field) it belongs to."""

    key: str
    message: str


class RegistryLoadError(Exception):
    """registry.yaml could not be read: bad YAML or a duplicate key."""


class _StrictConstructor(RoundTripConstructor):
    """Round-trip constructor that rejects duplicate mapping keys."""

    def construct_mapping(self, node, maptel=None, deep: bool = False):
        seen: set = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if key in seen:
                raise RegistryLoadError(f"duplicate key {key!r}")
            seen.add(key)
        return super().construct_mapping(node, maptel, deep=deep)


def _make_yaml() -> YAML:
    yaml = YAML(typ="rt")
    yaml.Constructor = _StrictConstructor
    yaml.preserve_quotes = True
    yaml.indent(mapping=2, sequence=2, offset=0)
    yaml.width = 4096  # never wrap long URLs
    return yaml


class Registry:
    """A parsed registry.yaml."""

    def __init__(self, data: CommentedMap | None, path: Path | None = None):
        self.data: CommentedMap = data if data is not None else CommentedMap()
        self.path = path

    @classmethod
    def from_string(cls, text: str) -> "Registry":
        """Parse registry text; raises RegistryLoadError on bad YAML or duplicate keys."""
        try:
            data = _make_yaml().load(text)
        except RegistryLoadError:
            raise
        except YAMLError as exc:
            raise RegistryLoadError(str(exc)) from exc
        return cls(data)

    @property
    def files(self) -> Mapping:
        """The `files` mapping (empty when missing or not a mapping)."""
        files = self.data.get("files")
        return files if isinstance(files, Mapping) else {}


def load_registry(path: Path) -> Registry:
    """Load registry.yaml from disk; raises RegistryLoadError on problems."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise RegistryLoadError(f"cannot read {path}: {exc}") from exc
    registry = Registry.from_string(text)
    registry.path = Path(path)
    return registry


def _pointer_key(error: Any) -> str:
    """Name the entry key (or field) a jsonschema error belongs to."""
    path = list(error.absolute_path)
    if len(path) >= 2 and path[0] == "files":
        return str(path[1])
    if path:
        return "/".join(str(p) for p in path)
    return "(registry)"


def validate(registry: Registry) -> list[Problem]:
    """Check the registry against the JSON Schema and every field rule.

    Returns one Problem per violation; empty means valid.
    """
    from jsonschema import Draft202012Validator

    schema = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    problems = [
        Problem(_pointer_key(err), err.message)
        for err in sorted(validator.iter_errors(registry.data), key=lambda e: list(e.absolute_path))
    ]

    data = registry.data
    version = data.get("schema_version")
    if isinstance(version, int) and version > SUPPORTED_SCHEMA_VERSION:
        problems.append(
            Problem(
                "schema_version",
                f"registry uses schema_version {version}; "
                f"this tool supports up to {SUPPORTED_SCHEMA_VERSION}",
            )
        )

    keys = list(registry.files.keys())
    for before, after in pairwise(keys):
        if before > after:
            problems.append(
                Problem("files", f"keys are not sorted: {after!r} should come before {before!r}")
            )

    for key, entry in registry.files.items():
        if isinstance(entry, Mapping) and entry.get("status") == "active" and not entry.get("licence"):
            problems.append(Problem(str(key), "active entry has no licence"))

    return problems


def _sort_files(files: CommentedMap) -> None:
    """Sort `files` keys in place, keeping each entry's comments and layout."""
    keys = list(files.keys())
    if keys == sorted(keys):
        return
    entries = dict(files.items())
    for key in keys:
        del files[key]
    for key in sorted(keys):
        files[key] = entries[key]


def save_registry(registry: Registry, path: Path | None = None) -> None:
    """Save the registry sorted; untouched entries stay byte-for-byte unchanged."""
    target = Path(path) if path is not None else registry.path
    if target is None:
        raise ValueError("no path to save to: pass path or set registry.path")
    files = registry.data.get("files")
    if isinstance(files, CommentedMap):
        _sort_files(files)
    _make_yaml().dump(registry.data, target.open("w", encoding="utf-8"))


def changed_keys(base_ref: str, registry_path: Path) -> set[str]:
    """Keys added or changed in registry_path since git ref `base_ref`."""
    registry_path = Path(registry_path).resolve()
    toplevel = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=registry_path.parent, capture_output=True, text=True, check=True,
    ).stdout.strip()
    rel = registry_path.relative_to(toplevel)
    base_run = subprocess.run(
        ["git", "show", f"{base_ref}:{rel}"],
        cwd=registry_path.parent, capture_output=True, text=True,
    )
    if base_run.returncode != 0:
        if "not in" in base_run.stderr or "does not exist" in base_run.stderr:
            # e.g. main has no registry yet: everything is new
            base = None
        else:
            raise RegistryLoadError(
                f"cannot read registry.yaml at {base_ref}: {base_run.stderr.strip()}"
            )
    else:
        base = Registry.from_string(base_run.stdout)
    current = load_registry(registry_path)

    changed = set()
    for key, entry in current.files.items():
        if base is None or key not in base.files:
            changed.add(str(key))
        elif _dump_entry(entry) != _dump_entry(base.files[key]):
            changed.add(str(key))
    return changed


def _dump_entry(entry: Any) -> str:
    import io

    buf = io.StringIO()
    _make_yaml().dump(entry, buf)
    return buf.getvalue()
