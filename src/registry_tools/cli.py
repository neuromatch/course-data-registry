"""Entry point for the `registry` command.

Every subcommand exits 0 on success and 1 on any failure, printing one line
per problem naming the entry's key.
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from registry_tools.add_entry import cmd_add_entry as _cmd_add_entry
from registry_tools.links import cmd_check_links as _cmd_check_links
from registry_tools.model import RegistryLoadError, load_registry, validate
from registry_tools.notebooks import cmd_check_notebooks as _cmd_check_notebooks

SUBCOMMANDS = ("validate", "add-entry", "check-links", "check-notebooks", "publish")


def cmd_validate(argv: argparse.Namespace) -> int:
    """Validate registry.yaml against the schema and field rules."""
    path = Path(argv.path)
    try:
        registry = load_registry(path)
    except RegistryLoadError as exc:
        print(f"{path}: {exc}")
        return 1
    problems = validate(registry)
    if problems:
        for problem in problems:
            print(f"{problem.key}: {problem.message}")
        return 1
    print(f"OK: {len(registry.files)} entries")
    return 0


def cmd_add_entry(argv: argparse.Namespace) -> int:
    """Add entries for the files of a published Zenodo record."""
    return _cmd_add_entry(argv)


def cmd_check_links(argv: argparse.Namespace) -> int:
    """Check every download link in the registry."""
    return _cmd_check_links(argv)


def cmd_check_notebooks(argv: argparse.Namespace) -> int:
    """Check fetch("...") names in notebooks against the registry."""
    return _cmd_check_notebooks(argv)


def cmd_publish(argv: argparse.Namespace) -> int:
    """Upload registry.yaml to Hugging Face and tag the commit."""
    print("publish: not implemented")
    return 0


_HANDLERS = {
    "validate": cmd_validate,
    "add-entry": cmd_add_entry,
    "check-links": cmd_check_links,
    "check-notebooks": cmd_check_notebooks,
    "publish": cmd_publish,
}


def build_parser() -> argparse.ArgumentParser:
    """Build the `registry` argument parser with its five subcommands."""
    parser = argparse.ArgumentParser(prog="registry", description=__doc__)
    subparsers = parser.add_subparsers(dest="subcommand", required=True)
    for name in SUBCOMMANDS:
        sub = subparsers.add_parser(name, description=_HANDLERS[name].__doc__)
        sub.set_defaults(func=_HANDLERS[name])
        if name == "validate":
            sub.add_argument("path", nargs="?", type=Path, default=Path("registry.yaml"),
                             help="path to registry.yaml (default: ./registry.yaml)")
        elif name == "add-entry":
            sub.add_argument("--record", type=int, required=True,
                             help="Zenodo record id (must be published)")
            sub.add_argument("--prefix", required=True,
                             help="key prefix COURSE/SECTION, e.g. cn/w1d2")
            sub.add_argument("--files", type=_csv, default=None,
                             help="comma-separated file names within the record (default: all)")
            sub.add_argument("--used-by", type=_csv, default=None,
                             help="comma-separated notebook names using these files")
            sub.add_argument("--no-mirror", action="store_true",
                             help="skip the Hugging Face mirror upload")
        elif name == "check-links":
            sub.add_argument("--changed", default=None, metavar="BASE_REF",
                             help="check only entries changed since this git ref "
                                  "(full mode: also verifies sha256)")
            sub.add_argument("--report", type=Path, default=None, metavar="PATH",
                             help="write a Markdown report to PATH")
        elif name == "check-notebooks":
            sub.add_argument("paths", nargs="*", default=None,
                             help="notebooks/modules to scan (default: ., recursively)")
            sub.add_argument("--registry", default="registry.yaml",
                             help="registry file, git ref, or URL (default: ./registry.yaml)")
    return parser


def _csv(value: str) -> list[str]:
    """Split a comma-separated CLI value, dropping empties."""
    return [part.strip() for part in value.split(",") if part.strip()]


def main(argv: Sequence[str] | None = None) -> int:
    """Run the `registry` command; returns the process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
