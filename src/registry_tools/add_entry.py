"""`registry add-entry`: stream a Zenodo record's files into the registry.

Flow: fetch the record (fail if unpublished, warn if outside the Neuromatch
Academy community) -> for each selected file stream-download it to a temp
file (verify Zenodo's MD5, compute SHA-256) -> unless `--no-mirror`, upload
to the HF dataset mirror and keep the commit oid -> build entries (Zenodo
URL first, then the HF resolve URL pinned to that commit) -> apply the
idempotent/replace rules -> save the registry sorted, untouched entries
byte-for-byte -> print changes and next steps.
"""

import hashlib
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

import requests
from ruamel.yaml.comments import CommentedMap, CommentedSeq

from registry_tools.mirror import HF_DATASET_REPO, Mirror
from registry_tools.model import Problem, RegistryLoadError, load_registry, save_registry
from registry_tools.zenodo import NEUMATCH_COMMUNITY, ZenodoError, fetch_record, spdx_license

CHUNK_SIZE = 1024 * 1024  # 1 MiB: add-entry never holds a whole file in memory
PREFIX_RE = re.compile(r"^[a-z0-9-]+/[a-z0-9-]+$")


class DownloadError(Exception):
    """A streamed download failed (MD5 mismatch or HTTP error)."""


@dataclass
class EntryChange:
    """One registry entry change produced by `build_entries`."""

    key: str
    action: str  # "added" | "replaced" | "unchanged"
    old_sha256: str | None
    new_sha256: str
    entry: CommentedMap | None  # None when unchanged


def unpack_for(filename: str) -> str:
    """The `unpack` value implied by a file extension."""
    lower = filename.lower()
    if lower.endswith(".zip"):
        return "zip"
    if lower.endswith((".tar", ".tar.gz", ".tgz")):
        return "tar"
    return "none"


def stream_download(
    url: str,
    dest: Path,
    expected_md5: str,
    session: requests.Session | None = None,
) -> str:
    """Stream `url` into `dest` in 1 MiB chunks; verify MD5; return SHA-256."""
    sess = session or requests.Session()
    sha256 = hashlib.sha256()
    md5 = hashlib.md5()
    with sess.get(url, stream=True, timeout=60) as response:
        response.raise_for_status()
        with open(dest, "wb") as handle:
            for chunk in response.iter_content(chunk_size=CHUNK_SIZE):
                if chunk:
                    handle.write(chunk)
                    sha256.update(chunk)
                    md5.update(chunk)
    if md5.hexdigest() != expected_md5:
        raise DownloadError(
            f"md5 mismatch for {url}: expected {expected_md5}, got {md5.hexdigest()}"
        )
    return sha256.hexdigest()


def _build_entry(
    record,
    zfile,
    sha256: str,
    hf_url: str | None,
    used_by: list[str] | None,
) -> CommentedMap:
    entry = CommentedMap()
    entry["sha256"] = sha256
    urls = CommentedSeq()
    urls.append(zfile.download_url)
    if hf_url:
        urls.append(hf_url)
    entry["urls"] = urls
    if record.doi:
        entry["doi"] = record.doi
    entry["licence"] = spdx_license(record.license_id)
    entry["source"] = record.title
    entry["unpack"] = unpack_for(zfile.key)
    if used_by:
        entry["used_by"] = CommentedSeq(used_by)
    entry["status"] = "active"
    return entry


def build_entries(
    record,
    prefix: str,
    files: list[str] | None,
    used_by: list[str] | None,
    mirror: Mirror | None,
    registry,
    session: requests.Session | None = None,
    tmpdir: Path | None = None,
) -> list:
    """Download selected record files and compute the entry changes.

    Returns one Problem per issue (missing file, bad prefix) or one
    EntryChange per selected file. Nothing is written to the registry here.
    """
    changes: list = []
    problems: list[Problem] = []

    if not PREFIX_RE.match(prefix):
        problems.append(Problem(key=prefix, message="prefix must look like COURSE/SECTION"))
        return problems

    selected = files if files else [f.key for f in record.files]

    if tmpdir is None:
        with tempfile.TemporaryDirectory(prefix="add-entry-") as tmp:
            return build_entries(record, prefix, files, used_by, mirror, registry,
                                 session=session, tmpdir=Path(tmp))
    tmp_root = Path(tmpdir)
    tmp_root.mkdir(parents=True, exist_ok=True)

    downloaded: list = []
    for name in selected:
        zfile = record.file(name)
        if zfile is None:
            problems.append(Problem(key=name, message=f"record {record.recid} has no file {name!r}"))
            continue
        key = f"{prefix}/{name}"
        dest = tmp_root / name
        try:
            sha256 = stream_download(zfile.download_url, dest, zfile.md5, session=session)
        except (DownloadError, requests.RequestException) as exc:
            problems.append(Problem(key=key, message=str(exc)))
            continue

        old = registry.files.get(key)
        old_sha = old.get("sha256") if old else None
        if old is not None and old_sha == sha256:
            changes.append(EntryChange(key=key, action="unchanged", old_sha256=old_sha,
                                       new_sha256=sha256, entry=None))
            continue

        downloaded.append((key, zfile, dest, sha256, old, old_sha))

    if problems:
        # Nothing is mirrored unless the whole batch downloaded and verified.
        return problems

    for key, zfile, dest, sha256, old, old_sha in downloaded:
        hf_url = None
        if mirror is not None:
            commit_oid = mirror.upload(dest, key)
            hf_url = f"https://huggingface.co/datasets/{mirror.repo_id}/resolve/{commit_oid}/{key}"

        entry = _build_entry(record, zfile, sha256, hf_url, used_by)
        if old is not None:
            # A refresh replaces the entry, keeps used_by/source, and
            # reactivates it even if it was deprecated.
            old_used_by = old.get("used_by")
            if old_used_by:
                merged = CommentedSeq(list(old_used_by))
                for nb in used_by or []:
                    if nb not in list(merged):
                        merged.append(nb)
                entry["used_by"] = merged
            old_source = old.get("source")
            if old_source:
                entry["source"] = old_source
            action = "replaced"
        else:
            action = "added"
        changes.append(EntryChange(key=key, action=action, old_sha256=old_sha,
                                   new_sha256=sha256, entry=entry))

    return problems + changes


def apply_entries(registry, changes: list[EntryChange]) -> None:
    """Apply added/replaced changes to the registry's `files` mapping."""
    files = registry.data.get("files")
    if files is None:
        files = CommentedMap()
        registry.data["files"] = files
    for change in changes:
        if change.entry is not None:
            files[change.key] = change.entry


def cmd_add_entry(argv, session: requests.Session | None = None) -> int:
    """Add entries for files of a published Zenodo record."""
    token = os.environ.get("HF_TOKEN")
    mirror = None
    if not argv.no_mirror:
        if not token:
            print("HF_TOKEN is required to mirror files (set it, or pass --no-mirror)")
            return 1
        mirror = Mirror(repo_id=HF_DATASET_REPO, token=token)

    try:
        record = fetch_record(argv.record, session=session)
    except ZenodoError as exc:
        print(f"record {argv.record}: {exc}")
        return 1

    if not record.in_community(NEUMATCH_COMMUNITY):
        print(f"warning: record {record.recid} is not in the {NEUMATCH_COMMUNITY} community")

    registry_path = Path("registry.yaml")
    try:
        registry = load_registry(registry_path)
    except RegistryLoadError as exc:
        print(f"{registry_path}: {exc}")
        return 1

    result = build_entries(
        record, argv.prefix, argv.files, argv.used_by, mirror, registry, session=session
    )
    problems = [item for item in result if isinstance(item, Problem)]
    changes = [item for item in result if isinstance(item, EntryChange)]

    for problem in problems:
        print(f"{problem.key}: {problem.message}")
    if problems:
        return 1

    apply_entries(registry, changes)

    added = replaced = unchanged = 0
    for change in changes:
        if change.action == "added":
            added += 1
            print(f"added: {change.key} sha256 {change.new_sha256}")
        elif change.action == "replaced":
            replaced += 1
            print(f"replaced: {change.key}")
            print(f"  old sha256: {change.old_sha256}")
            print(f"  new sha256: {change.new_sha256}")
        else:
            unchanged += 1
            print(f"unchanged: {change.key}")

    if added or replaced:
        save_registry(registry, registry_path)
        print(f"updated registry.yaml: {added} added, {replaced} replaced, {unchanged} unchanged")
    else:
        print("registry.yaml unchanged")

    print("Next steps:")
    print("  git add registry.yaml")
    print('  git commit -m "registry: add course data"')
    print("  git push -u origin <branch>")
    print("  gh pr create --fill")
    return 0
