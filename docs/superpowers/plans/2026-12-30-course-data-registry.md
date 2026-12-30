# course-data-registry Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the `course-data-registry` repo: `registry.yaml` (schema_version 1), its JSON Schema, a `registry` CLI with five subcommands (`validate`, `add-entry`, `check-links`, `check-notebooks`, `publish`), four CI workflows, and offline tests.

**Architecture:** One Python package `registry-tools` (`src/registry_tools/`) installing a `registry` console script. `model.py` owns loading/validating/saving the YAML (ruamel round-trip keeps untouched entries byte-for-byte); `zenodo.py`, `mirror.py`, `links.py`, `notebooks.py` are narrow seams that `cli.py` orchestrates. All tests run offline: recorded Zenodo JSON, a mocked HF client behind `mirror.Mirror`, and a threaded `http.server` for link checks.

**Tech Stack:** Python 3.14 (pinned; `requires-python >= 3.11`), ruamel.yaml, jsonschema, requests, huggingface_hub, pytest, hatchling, ruff, uv.

**Spec:** `docs/superpowers/specs/2026-12-30-course-data-registry-design.md` and `SPEC.md` (committed in Task 1) — the shared contract tab plus the Registry repo spec.

## Global Constraints

- Python 3.14 pinned in `.tool-versions` (with `uv 0.13.4`); `requires-python = ">=3.11"`.
- Dependencies only: `ruamel.yaml`, `jsonschema`, `requests`, `huggingface_hub` (+ `pytest` as test extra).
- Every subcommand exits 0 on success, 1 on any failure, and prints one line per problem naming the entry's key.
- Registry format is fixed (SPEC.md shared contract): keys `course/section/file`, sorted under `files`; `sha256` 64 lowercase hex; `urls` one or more https links, no duplicates, in order of preference; `licence` required when `status: active`; `unpack` in `none|zip|tar`; `status` in `active|deprecated`; `schema_version` integer, supported value 1.
- `ruamel.yaml` round-trip: saving a registry leaves untouched entries byte-for-byte unchanged.
- `add-entry` streams downloads to disk (never holds >5 GB in memory), checks Zenodo's MD5, computes SHA-256.
- Release tags are `YYYY.N` (e.g. `2027.1`) and never move.
- No test needs a token or network access. Only CI's link checks touch the network.
- Ruff: line-length 120, `target-version = "py311"`, select `["E","F","W","I","B","UP","D100","D101","D102","D103"]`, ignore `["E501","UP031"]`, `tests/**` ignores `["E402","D"]` — copied from `neuromatch/course-kit`.
- Build on branch `registry-tools`; one PR at the end for owner review. Do not push tags, publish, or rotate tokens.

## Review Focus

The spec implies these input classes; each is pinned by a named test in the owning task:

1. **Registry file with no `files:` key at all** (or empty file) → `validate` reports a problem and exits 1, never crashes. (Task 2: `test_validate_empty_file_reports_problem`)
2. **`--files NAME` naming a file the Zenodo record doesn't have** → `add-entry` exits 1 with one line naming the missing name, writes nothing. (Task 6: `test_add_entry_missing_file_fails`)
3. **Key already exists as `deprecated` and gets a new SHA-256** → replaced entry returns to `status: active` (owner decision: a refresh reactivates), keeps `used_by`/`source`. (Task 6: `test_add_entry_replaces_deprecated_entry`)
4. **`check-links` link that answers 405 to HEAD** → falls back to a 1-byte ranged GET and still passes. (Task 7: `test_head_refused_falls_back_to_get`)
5. **`check-notebooks --registry` pointing at a nonexistent git ref** → exits 1 naming the ref, not a traceback. (Task 8: `test_unknown_registry_ref_fails`)
6. **`publish --tag 2027-1`** (not `YYYY.N`) → exits 1 before any upload. (Task 9: `test_bad_tag_name_fails`)
7. **Registry entry whose `urls` contains a duplicate** → `validate` fails naming the key. (Task 2: `test_duplicate_url_fails`)
8. **`add-entry` on a record that isn't published (draft/deleted)** → exits 1; on a record outside the Neuromatch Academy community → warns but proceeds. (Task 4: `test_unpublished_record_raises`, `test_community_check`)

## File Structure

```
course-data-registry/
  SPEC.md                                  # shared contract + registry spec, as Markdown (Task 1)
  registry.yaml                            # sample registry, schema_version 1, 2 entries (Task 2)
  .tool-versions                           # uv 0.13.4, python 3.14 (Task 1)
  pyproject.toml                           # hatchling; name registry-tools; script registry (Task 1)
  ruff.toml                                # copied from course-kit (Task 1)
  uv.lock                                  # committed (Task 1)
  schema/registry.schema.json              # JSON Schema for the format (Task 2)
  src/registry_tools/
    __init__.py
    cli.py                                 # argparse entry: main(argv) -> int; cmd_* per subcommand
    model.py                               # load/validate/sort/save + field rules
    zenodo.py                              # fetch_record, ZenodoRecord/ZenodoFile
    mirror.py                              # Mirror: HF dataset upload + tags
    links.py                               # link checks, rate limiter, report writer
    notebooks.py                           # fetch("...") scanner
  tests/
    fixtures/
      zenodo_record.json                   # recorded live response (recid 21364415)
      zenodo_record_unpublished.json       # same shape, status "draft"
      notebook.ipynb                       # sample notebook with fetch() calls
      helper.py                            # sample .py with fetch() calls
    test_model.py test_cli.py test_validate_cmd.py
    test_zenodo.py test_mirror.py test_add_entry.py
    test_links.py test_notebooks.py test_publish.py
  .github/workflows/pr.yml weekly.yml release.yml check-notebooks.yml
  CONTRIBUTING.md README.md
  docs/superpowers/specs/…  docs/superpowers/plans/…
```

---

### Task 1: Scaffolding, SPEC.md, conventions

**Files:**
- Create: `pyproject.toml`, `.tool-versions`, `ruff.toml`, `SPEC.md`, `src/registry_tools/__init__.py`, `src/registry_tools/cli.py` (stub), `tests/test_cli.py`, `docs/superpowers/specs/2026-12-30-course-data-registry-design.md` (exists), `docs/superpowers/plans/2026-12-30-course-data-registry.md` (this file)
- Create branch: `registry-tools` off `main`

**Interfaces:**
- Consumes: nothing.
- Produces: `registry_tools.cli.main(argv: list[str] | None = None) -> int` (argparse skeleton, subcommands `validate|add-entry|check-links|check-notebooks|publish` dispatching to `cmd_*` functions that don't exist yet — stubs return 0 with a "not implemented" line until Task 3+ fills them). Distribution name `registry-tools`; console script `registry = "registry_tools.cli:main"`.

- [ ] **Step 1: Create the branch**

```bash
git checkout -b registry-tools
```

- [ ] **Step 2: Write `pyproject.toml`**

hatchling build backend; `[project] name = "registry-tools"`, `version = "0.0.1"`, `requires-python = ">=3.11"`, dependencies `ruamel.yaml`, `jsonschema`, `requests`, `huggingface_hub`; optional-dependencies `test = ["pytest"]`; `[project.scripts] registry = "registry_tools.cli:main"`; `[tool.hatch.build.targets.wheel] packages = ["src/registry_tools"]`.

- [ ] **Step 3: Write `.tool-versions` and `ruff.toml`**

`.tool-versions`:
```
uv 0.13.4
python 3.14
```
`ruff.toml`: copy `neuromatch/course-kit/ruff.toml` verbatim, changing only `target-version = "py311"` and `src = ["src", "tests"]`.

- [ ] **Step 4: Sync the environment**

Run: `uv sync --extra test`
Expected: `.venv` on Python 3.14 with all deps; `uv.lock` created.

- [ ] **Step 5: Write the failing test**

```python
# tests/test_cli.py
from registry_tools.cli import main

def test_help_exits_zero(capsys):
    assert main(["--help"]) == 0

def test_unknown_subcommand_exits_nonzero():
    with pytest.raises(SystemExit) as exc:
        main(["nope"])
    assert exc.value.code != 0
```

- [ ] **Step 6: Run to verify failure, then implement the CLI skeleton**

`cli.py`: `main(argv=None) -> int` with `argparse.ArgumentParser(prog="registry")` and five subparsers, each `set_defaults(func=cmd_<name>)`; `cmd_*` stubs print `"<name>: not implemented"` and return 0; unknown/missing subcommand → `parser.error` (raises `SystemExit(2)`, the test asserts `!= 0`); `main` returns the func's int.

Run: `uv run pytest tests/test_cli.py -v` → PASS.

- [ ] **Step 7: Write `SPEC.md`**

The shared-contract tab + Registry repo spec + "How agents work" bullets from the owner's message, exported as Markdown, with the field table. Also record the verified Zenodo API facts (below) in a "Zenodo API (verified 2026-12-30)" section.

- [ ] **Step 8: Commit**

```bash
git add -A && git commit -m "scaffold registry-tools package, spec and conventions"
```

---

### Task 2: JSON Schema + `model.py` (load, validate, sort, save)

**Files:**
- Create: `schema/registry.schema.json`, `src/registry_tools/model.py`, `registry.yaml` (2 sample entries), `tests/test_model.py`
- Modify: `tests/test_cli.py` (none)

**Interfaces:**
- Consumes: nothing.
- Produces (used by Tasks 3, 6, 7, 8, 9):
  - `SUPPORTED_SCHEMA_VERSION = 1`
  - `class Problem: key: str; message: str` (key is the `files` key, or a field path like `schema_version` when not entry-scoped)
  - `class RegistryLoadError(Exception)` — YAML parse error or duplicate key
  - `load_registry(path: Path) -> Registry` (round-trip; **raises `RegistryLoadError` on duplicate keys**)
  - `class Registry: .path, .data (CommentedMap), .files (Mapping)`; `Registry.from_string(text) -> Registry` for tests
  - `validate(reg: Registry) -> list[Problem]` — schema check + every field rule
  - `save_registry(reg: Registry, path: Path | None = None) -> None` — sorts `files` keys, byte-for-byte otherwise
  - `changed_keys(base_ref: str, registry_path: Path) -> set[str]` — keys added or whose entry text changed since `base_ref` (via `git show base_ref:registry_path`)

- [ ] **Step 1: Write the failing tests** (`tests/test_model.py`)

Fixtures as inline YAML strings via `Registry.from_string`. Tests (name → assertion):
- `test_valid_registry_no_problems` — the 2-entry sample validates to `[]`.
- `test_empty_file_reports_problem` — empty/`files`-less text → ≥1 Problem, no crash.
- `test_schema_version_two_rejected` — `schema_version: 2` → Problem with key `schema_version`, message mentioning supported version.
- `test_unsorted_keys_fail` — `b/x.npz` before `a/y.npz` → Problem naming `files` order.
- `test_duplicate_key_fails` — same key twice → `RegistryLoadError` from `load_registry` (this needs a real file: `tmp_path`).
- `test_active_without_licence_fails`, `test_deprecated_without_licence_ok`.
- `test_bad_sha256_fails` — 63 chars and one uppercase char each fail.
- `test_bad_key_pattern_fails` — `CN/w1d2/x.npz`, `cn/W1/x.npz`, `cn/w1d2/x npz.npz` fail; `cn/projects/x.npz` and `cn/w1d2/example_spikes.npz` pass.
- `test_duplicate_url_fails` — same https URL twice in `urls`.
- `test_http_url_fails` — `http://` in `urls`.
- `test_bad_unpack_fails` — `unpack: rar`.
- `test_bad_status_fails` — `status: archived`.
- `test_missing_sha256_fails`, `test_missing_urls_fails`.
- `test_save_sorts_and_preserves_bytes` — load a registry with unsorted keys **and** comments/quotes on one entry, `save_registry`, then: `files` keys sorted; the untouched entry's block (comment, quoting, indentation) is byte-identical in the output.
- `test_changed_keys` — write registry v1, commit on a temp git repo, modify one entry + add one, `changed_keys("HEAD")` returns exactly those keys.

- [ ] **Step 2: Run to verify failures**

Run: `uv run pytest tests/test_model.py -v` → all FAIL (`model` doesn't exist).

- [ ] **Step 3: Write `schema/registry.schema.json`**

Draft 2020-12. `schema_version`: integer, `const: 1` is too strict for future compat — use `minimum: 1` in schema and let `model.validate` reject > `SUPPORTED_SCHEMA_VERSION` with the friendly message. `files`: object, `propertyNames` pattern `^[a-z0-9-]+/[a-z0-9-]+/[A-Za-z0-9._-]+$` (filename pattern decided as ASCII letters/digits/`.`/`_`/`-`, no spaces), `additionalProperties` → entry object with:
- `sha256`: `^[0-9a-f]{64}$`, required
- `urls`: array, `minItems: 1`, items `^https://`, uniqueItems true, required
- `doi`: `^10\.\d{4,9}/\S+$`
- `licence`: string (minLength 1)
- `source`: string
- `unpack`: enum `["none","zip","tar"]`
- `used_by`: array of strings
- `status`: enum `["active","deprecated"]`, required
required: `sha256`, `urls`, `status`.

- [ ] **Step 4: Implement `model.py`**

- Round-trip load: `YAML()` with `rt` (RoundTripRepresenter), `preserve_quotes=True`, indent mapping 2. Duplicate keys: subclass the constructor so `construct_mapping` raises `RegistryLoadError` on a repeated key.
- `validate`: run `jsonschema` (first error → one Problem keyed by its JSON pointer's last segment), then the field rules JSON Schema can't express with key-naming messages: sortedness of `files` keys, `schema_version <= SUPPORTED_SCHEMA_VERSION`, active⇒licence. One Problem per rule violation; rules that name a key name the key.
- `save_registry`: sort `files` keys in place on the CommentedMap, dump to `path` (default `reg.path`).
- `changed_keys`: `git show <ref>:<relpath>` → parse both registries → keys present in current but not base, plus keys whose dumped entry text differs (compare `yaml.dump` of each entry, not bytes, so reordering inside an entry counts as changed).

- [ ] **Step 5: Run to verify passes**

Run: `uv run pytest tests/test_model.py -v` → PASS.

- [ ] **Step 6: Write the sample `registry.yaml`**

`schema_version: 1` and two entries per the shared contract example: `cn/w1d2/example_spikes.npz` (64-hex placeholder sha256 — compute real ones in Task 6's pilot; any 64 lowercase hex passes validate) and one more plausible entry (e.g. `cn/w1d3/tutorials/tutorial1.pdf`, `licence: CC-BY-4.0`, `used_by: [W1D3_Tutorial1]`, `status: active`). Keys sorted. Run `uv run python -c "from registry_tools.model import *; r=load_registry(__import__('pathlib').Path('registry.yaml')); print(validate(r))"` → `[]`.

- [ ] **Step 7: Commit**

```bash
git add -A && git commit -m "add registry schema, model and sample registry"
```

---

### Task 3: `registry validate` CLI

**Files:**
- Modify: `src/registry_tools/cli.py`
- Test: `tests/test_validate_cmd.py`

**Interfaces:**
- Consumes: `model.load_registry`, `model.validate`, `model.Problem`.
- Produces: `cmd_validate(argv) -> int` wired to `registry validate [PATH]`; PATH defaults to `registry.yaml` in cwd.

- [ ] **Step 1: Write the failing tests**

- `test_validate_ok_exits_zero` — sample registry file in `tmp_path` → exit 0, stdout has no problem lines.
- `test_validate_problems_one_line_each` — registry with 3 bad entries → exit 1, each stdout line contains the offending key.
- `test_validate_missing_file_exits_one` — nonexistent PATH → exit 1, message names the path.
- `test_validate_duplicate_key_exits_one` — duplicate key → exit 1 via `RegistryLoadError`, one line.
- `test_validate_5000_entries_under_5_seconds` — generate 5,000 valid entries in memory, write, time `cmd_validate` → < 5.0 s.

- [ ] **Step 2: Run to verify failure** — `uv run pytest tests/test_validate_cmd.py -v` → FAIL.

- [ ] **Step 3: Implement `cmd_validate`**

argparse subparser `validate` with optional positional `path` (default `Path("registry.yaml")`). Load → `RegistryLoadError` → print one line, return 1. Validate → print `f"{p.key}: {p.message}"` per Problem, return 1 if any, else 0 with a success line (`"OK: N entries"`).

- [ ] **Step 4: Run to verify passes** — `uv run pytest tests/test_validate_cmd.py -v` → PASS; also `uv run registry validate` on the repo root → exit 0.

- [ ] **Step 5: Commit**

```bash
git add -A && git commit -m "implement registry validate"
```

---

### Task 4: `zenodo.py` + recorded fixture

**Files:**
- Create: `src/registry_tools/zenodo.py`, `tests/fixtures/zenodo_record.json`, `tests/fixtures/zenodo_record_unpublished.json`
- Test: `tests/test_zenodo.py`

**Interfaces:**
- Consumes: nothing (requests).
- Produces (used by Task 6):
  - `NEUMATCH_COMMUNITY = "neuromatchacademy"` (confirmed at pilot; warning-only)
  - `class ZenodoFile: key: str; size: int; md5: str; download_url: str` (`download_url = https://zenodo.org/records/{recid}/files/{key}?download=1`)
  - `class ZenodoRecord: recid: int; doi: str; published: bool; communities: list[str]; license_id: str; title: str; files: list[ZenodoFile]`; `.file(key) -> ZenodoFile | None`; `.in_community(slug) -> bool`
  - `fetch_record(record_id: int, session: requests.Session | None = None) -> ZenodoRecord` — raises `ZenodoError` on HTTP failure or missing record
  - `spdx_license(zenodo_id: str) -> str` — `cc-by-4.0` → `CC-BY-4.0` (upper-case the SPDX-known form; verified: live API returns lowercase `metadata.license.id`)

Verified API shape (record 21364415, recorded as fixture): top-level `recid`, `doi`, `status` (`"published"`/`"draft"`), `metadata.{title, license.id, communities: [{id}]}`, `files: [{key, size, checksum: "md5:<hex>", links.self}]`.

- [ ] **Step 1: Record the fixtures**

```bash
curl -s "https://zenodo.org/api/records/21364415" > tests/fixtures/zenodo_record.json
```
Second fixture: same JSON with `status` set to `"draft"` (and one file removed to exercise `--files` misses).

- [ ] **Step 2: Write the failing tests**

Load fixture via `fetch_record(21364415, session=<stub returning fixture JSON>)`:
- `test_parses_record` — recid/doi/title/license_id `cc-by-4.0`, files include `figure.png` with md5 `656b3bcfda9eaffabf2bb71e67e463ec`.
- `test_download_url_format` — `https://zenodo.org/records/21364415/files/figure.png?download=1`.
- `test_file_lookup` — `.file("figure.png")` works, `.file("nope.npz")` is None.
- `test_unpublished_raises` — draft fixture → `ZenodoError` mentioning "not published".
- `test_community_check` — `in_community("neuromatch")` True, `in_community("neuromatchacademy")` False.
- `test_spdx_license` — `spdx_license("cc-by-4.0") == "CC-BY-4.0"`.
- `test_http_error_raises` — stub raising `requests.HTTPError` → `ZenodoError`.

- [ ] **Step 3: Run to verify failure** → `uv run pytest tests/test_zenodo.py -v` FAIL.

- [ ] **Step 4: Implement `zenodo.py`** — dataclasses + `fetch_record` hitting `https://zenodo.org/api/records/{id}`; parse per the verified shape; `md5:` prefix stripped from `checksum`.

- [ ] **Step 5: Run to verify passes** → PASS. Commit: `git commit -am "add zenodo record client with recorded fixture"`.

---

### Task 5: `mirror.py` (Hugging Face seam)

**Files:**
- Create: `src/registry_tools/mirror.py`
- Test: `tests/test_mirror.py`

**Interfaces:**
- Consumes: `huggingface_hub.HfApi`.
- Produces (used by Tasks 6, 9):
  - `HF_DATASET_REPO = "neuromatch/course-data"` (org name confirmed before pilot)
  - `class Mirror: __init__(self, repo_id: str = HF_DATASET_REPO, token: str | None = None)`; `.upload(local_path: Path, path_in_repo: str) -> str` (returns the new commit oid, `repo_type="dataset"`); `.list_tags() -> list[str]`; `.create_tag(tag: str, revision: str) -> None` (raises `MirrorError` if the tag exists)

- [ ] **Step 1: Write the failing tests** — fake `HfApi` injected via monkeypatch on `mirror.HfApi`:
- `test_upload_returns_commit_oid` — fake returns an object with `.oid`; assert pass-through and that `upload_file` got `repo_type="dataset"`, `path_in_repo` equal to the registry key path.
- `test_upload_uses_token` — token passed through.
- `test_list_tags_and_create_tag` — fake tag list; `create_tag` on an existing tag raises `MirrorError` naming the tag; on a new tag calls the API with `revision`.

- [ ] **Step 2: Run to verify failure** → FAIL.

- [ ] **Step 3: Implement `mirror.py`** — thin wrapper; `from huggingface_hub import HfApi, HfApiFactory`-free; construct `HfApi(token=...)` in `__init__` (token optional so `--dry-run` and tests work without one).

- [ ] **Step 4: Run to verify passes** → PASS. Commit: `git commit -am "add huggingface mirror seam"`.

---

### Task 6: `registry add-entry`

**Files:**
- Create: `src/registry_tools/add_entry.py` (orchestration; `cli.py` delegates)
- Modify: `src/registry_tools/cli.py`
- Test: `tests/test_add_entry.py`, `tests/fixtures/zenodo_record.json` (from Task 4)

**Interfaces:**
- Consumes: `zenodo.fetch_record`, `zenodo.ZenodoRecord`, `zenodo.spdx_license`, `mirror.Mirror`, `model.load_registry/save_registry/validate`.
- Produces: `cmd_add_entry(argv) -> int` with flags `--record ID` (required), `--prefix COURSE/SECTION` (required), `--files NAME,...`, `--used-by NB,...`, `--no-mirror`. Plus testable helpers:
  - `stream_download(url, dest: Path, expected_md5: str, session=None) -> str` (returns sha256; streams in 1 MiB chunks; raises `DownloadError` on md5 mismatch)
  - `build_entries(record, prefix, files, used_by, mirror, registry) -> list[Problem | EntryChange]` and `apply_entries(registry, changes) -> None` — the replace/idempotent logic, separated so tests need no I/O.

CLI grammar: `registry add-entry --record ID --prefix COURSE/SECTION [--files NAME,...] [--used-by NB,...] [--no-mirror]`.

- [ ] **Step 1: Write the failing tests**

Mock `fetch_record` (fixture) and `Mirror` (fake); `stream_download` tested separately against a local `http.server` file.
- `test_stream_download_md5_and_sha256` — served file → correct sha256 returned; wrong md5 → `DownloadError`.
- `test_stream_download_is_chunked` — served >5 GB impossible in test: instead assert `stream_download` never calls `.content`/`.text` (spy on response) — i.e. uses `iter_content`.
- `test_add_entry_writes_valid_entries` — record 21364415, prefix `cn/w1d2`, no `--files` → registry gains `cn/w1d2/figure.png` with sha256 (computed from served bytes), `urls` = [zenodo link, hf link pinned to fake commit], `doi` `10.5281/zenodo.21364415`, `licence` `CC-BY-4.0`, `unpack: none`, `status: active`; `validate(reg)` == `[]`.
- `test_add_entry_files_flag_filters` — `--files figure.png` writes only that file; unknown name → exit 1 naming it, registry unchanged.
- `test_add_entry_unpack_from_extension` — `.zip` → zip; `.tar.gz`/`.tgz`/`.tar` → tar; `.npz` → none (build a second fixture record with such files, or unit-test the pure `unpack_for(name)` helper).
- `test_add_entry_idempotent` — run twice with same sha → second run prints "unchanged", registry bytes unchanged.
- `test_add_entry_replaces_changed_sha` — existing entry, new sha → sha256+urls replaced, `used_by`/`source` kept, stdout prints old and new sha256; entry returns to `active` if it was `deprecated`.
- `test_add_entry_no_mirror` — `--no-mirror` → urls hold only the Zenodo link; Mirror never constructed.
- `test_add_entry_warns_community` — record's community ≠ `neuromatchacademy` → warning line mentioning the community, still succeeds.
- `test_add_entry_unpublished_fails` — draft fixture → exit 1.
- `test_add_entry_prints_next_steps` — stdout ends with branch/commit/PR hints; `validate` still passes after.
- `test_add_entry_used_by` — `--used-by W1D2_Tutorial1` → `used_by: [W1D2_Tutorial1]`.

- [ ] **Step 2: Run to verify failure** → FAIL.

- [ ] **Step 3: Implement `add_entry.py` + wire `cli.py`**

Flow: fetch record (fail if unpublished; warn if not in community) → for each selected file: `stream_download` to a `tempfile` (md5 verify, sha256) → unless `--no-mirror`, `mirror.upload(dest, path_in_repo=key)` keeping the commit oid → build entry (urls: zenodo then HF-pinned `https://huggingface.co/datasets/{repo}/resolve/{commit}/{key}`; doi/licence from record via `spdx_license`; `unpack_for`; status active) → apply idempotent/replace rules → `save_registry` (sorted; untouched entries byte-for-byte) → print problems/changes + next steps. Exit 1 if any Problem.

- [ ] **Step 4: Run to verify passes** → `uv run pytest tests/test_add_entry.py tests/test_validate_cmd.py -v` PASS.

- [ ] **Step 5: Commit** — `git commit -am "implement registry add-entry"`.

---

### Task 7: `registry check-links`

**Files:**
- Create: `src/registry_tools/links.py`
- Modify: `src/registry_tools/cli.py`
- Test: `tests/test_links.py`

**Interfaces:**
- Consumes: `model.load_registry`, `model.changed_keys`, `model.validate`.
- Produces:
  - `class RateLimiter: __init__(self, interval: float = 1.0, clock=time.monotonic)`; `.wait(host: str) -> None` — at most 1 request/second per host
  - `class LinkResult: key: str; url: str; status: int | None; ok: bool; error: str | None; sha256_ok: bool | None`
  - `check_link(url, session, limiter, timeout=30.0, retries=3) -> LinkResult` — HEAD following redirects; on 405/501 fall back to GET with `Range: bytes=0-0`; retry on 429/5xx/connection errors with backoff (0.5 s × 2^attempt, injectable sleep)
  - `check_registry(reg, session=None, limiter=None, changed: set[str] | None = None, verify_sha: bool = False) -> list[LinkResult]` — `changed`/`verify_sha` = full mode: download in full, compare sha256
  - `write_report(results, path: Path) -> None` — Markdown table: key | link | status | error
  - `cmd_check_links(argv) -> int` — `--changed BASE_REF`, `--report PATH`

- [ ] **Step 1: Write the failing tests** — threaded `http.server` serving: `/ok.npz` (200), `/redirect.npz` (301→`/ok.npz`), `/missing.npz` (404), `/ratelimited.npz` (429 then 200), `/nohead.npz` (405 to HEAD, 200 to ranged GET), `/wrong.npz` (200, wrong bytes for sha).
- `test_ok_link` / `test_redirect_followed` / `test_missing_link_fails` / `test_rate_limited_retries_then_succeeds` / `test_head_refused_falls_back_to_get`
- `test_full_mode_checks_sha256` — `verify_sha=True`: `/wrong.npz` → `sha256_ok False`; `/ok.npz` → True.
- `test_rate_limiter_paces_per_host` — fake clock: 3 requests to one host → sleeps ≥ 2×interval; different hosts don't share the budget.
- `test_report_markdown` — `write_report` output has header + one row per result with key/link/status/error.
- `test_changed_mode_uses_git` — tmp git repo: registry with entry A changed and B added since HEAD → `cmd_check_links --changed HEAD` checks only A and B's links.
- `test_exit_codes` — any failing link → exit 1; all ok → 0. `--report` file exists with table.

- [ ] **Step 2: Run to verify failure** → FAIL.

- [ ] **Step 3: Implement `links.py` + wire `cli.py`** — `--changed` loads base registry via `git show`, diffs with `model.changed_keys`, then full-checks those; default quick-checks every entry's every url. Failure → one line per bad link naming the key.

- [ ] **Step 4: Run to verify passes** → PASS. Commit: `git commit -am "implement registry check-links"`.

---

### Task 8: `registry check-notebooks`

**Files:**
- Create: `src/registry_tools/notebooks.py`
- Modify: `src/registry_tools/cli.py`
- Test: `tests/test_notebooks.py`, `tests/fixtures/notebook.ipynb`, `tests/fixtures/helper.py`

**Interfaces:**
- Consumes: `model.load_registry` (from a path, a git ref via `git show REF:registry.yaml`, or an https URL).
- Produces:
  - `class FetchCall: name: str | None; literal: bool; location: str` (`location` = `path:cell-or-line`)
  - `find_fetch_calls(path: Path) -> list[FetchCall]` — `.ipynb`: JSON-parse, `ast.parse` each code cell; `.py`: `ast.parse` the file. Match `Call` where func is `Name("fetch")` or `Attribute(attr="fetch", value=Name("nma_data"))` with ≥1 arg; arg 0 `Constant(str)` → `literal=True, name=value`; else `literal=False`.
  - `cmd_check_notebooks(argv) -> int` — `PATH...` (files or dirs; glob `**/*.ipynb` + `**/*.py` for dirs), `--registry REF_OR_URL` (default `registry.yaml` in cwd)

- [ ] **Step 1: Write the failing tests**

Fixtures: `notebook.ipynb` with code cells calling `fetch("cn/w1d2/example_spikes.npz")`, `fetch('cn/w1d3/tutorials/tutorial1.pdf')`, `nma_data.fetch("cn/w1d2/example_spikes.npz")`, and `fetch(name_var)` (non-literal). `helper.py` with `nma_data.fetch("cn/w1d2/example_spikes.npz")`.
- `test_finds_literal_calls` — counts and names as above; non-literal call has `literal=False`.
- `test_missing_name_fails` — registry with only `cn/w1d2/example_spikes.npz` → exit 1, one line per missing name with its location; deprecated name → warning line, exit 0.
- `test_nonliteral_warns` — `fetch(name_var)` → warning "not a literal", exit 0.
- `test_registry_from_url` — monkeypatched URL fetch returning registry text → same results.
- `test_registry_from_git_ref` — tmp git repo, `--registry HEAD` reads that version.
- `test_unknown_registry_ref_fails` — `--registry v9.9` → exit 1 naming `v9.9`, no traceback.
- `test_directory_scan` — passing a directory finds both fixture files.

- [ ] **Step 2: Run to verify failure** → FAIL.

- [ ] **Step 3: Implement `notebooks.py` + wire `cli.py`** — load registry (path/ref/URL), scan, report: missing → problem lines (exit 1); deprecated + non-literal → warning lines.

- [ ] **Step 4: Run to verify passes** → PASS. Commit: `git commit -am "implement registry check-notebooks"`.

---

### Task 9: `registry publish`

**Files:**
- Modify: `src/registry_tools/cli.py`, `src/registry_tools/mirror.py` (tag-exists check already in Task 5)
- Test: `tests/test_publish.py`

**Interfaces:**
- Consumes: `model.load_registry/validate`, `mirror.Mirror`.
- Produces: `cmd_publish(argv) -> int` — `--tag TAG` (required), `--dry-run`. Rules: TAG must match `^\d{4}\.\d+$`; validate first; dry-run prints the planned upload (registry.yaml → dataset root) and needs no token; real run uploads `registry.yaml` to `path_in_repo="registry.yaml"`, then `create_tag(TAG, revision=<commit oid>)`; fails if the tag already exists.

- [ ] **Step 1: Write the failing tests** (fake Mirror)
- `test_dry_run_no_token` — works with `token=None`, prints plan, no upload calls.
- `test_publish_uploads_and_tags` — upload called with `registry.yaml` at repo root; `create_tag` with the returned commit oid.
- `test_existing_tag_fails` — `MirrorError` from duplicate tag → exit 1 naming the tag.
- `test_bad_tag_name_fails` — `2027-1` → exit 1, no Mirror constructed.
- `test_invalid_registry_fails_before_upload`.

- [ ] **Step 2: Run to verify failure** → FAIL.

- [ ] **Step 3: Implement + wire** → PASS (`uv run pytest tests/test_publish.py -v`). Commit: `git commit -am "implement registry publish"`.

---

### Task 10: CI workflows

**Files:**
- Create: `.github/workflows/pr.yml`, `weekly.yml`, `release.yml`, `check-notebooks.yml`
- Test: none (YAML); verified by pushing the PR.

**Interfaces:**
- Consumes: the five subcommands. All jobs use `astral-sh/setup-uv` + `uv sync` (uv reads `.tool-versions` for python 3.14).

- [ ] **Step 1: `pr.yml`** — `on: pull_request`; jobs: lint (ruff), validate + unit tests (`uv run registry validate`, `uv run pytest`), then `check-links --changed origin/main` (needs `fetch-depth: 0` on checkout; `origin/main` available via the merge ref — use `git fetch origin main` then `--changed origin/main`). Forks get no secrets (default `pull_request`).

- [ ] **Step 2: `weekly.yml`** — `on: schedule: cron "0 9 * * 1"` + `workflow_dispatch`; runs `check-links --report links-report.md`; on failure opens or updates one issue labelled `broken-link` with the report body (permissions `issues: write`, `gh` CLI with `GITHUB_TOKEN`; find existing open `broken-link` issue → comment/update, else create).

- [ ] **Step 3: `release.yml`** — `on: push: tags: ["[0-9]+\\.[0-9]+"]` **and `workflow_dispatch`**; on a tag push: `registry validate` then `registry publish --tag "$GITHUB_REF_NAME"` with `HF_TOKEN` secret (env from `secrets.HF_TOKEN`); on dispatch: `registry validate` + `registry publish --dry-run` (the done-when "release.yml runs green with publish --dry-run" path; needs no token).

- [ ] **Step 4: `check-notebooks.yml`** — `on: workflow_call` with inputs `registry` (string, the caller's pinned release ref, e.g. `2027.1`) and `paths` (string, default `.`); job checks out the caller repo, installs registry-tools from `neuromatch/course-data-registry` (pip/uv from git at the default ref), runs `registry check-notebooks <paths> --registry <registry>`.

- [ ] **Step 4b: self-test the reusable workflow in `pr.yml`** — a `notebooks` job in `pr.yml` that does `uses: ./.github/workflows/check-notebooks.yml` with `registry: HEAD` and `paths: tests/fixtures` (the fixture notebooks + `helper.py`), so the done-when "check-notebooks.yml runs green on a test pull request" is proven without a course repo.

- [ ] **Step 5: Sanity-check the YAML** (renumber: Steps 5–6 below)

Run: `uv run python -c "import yaml,glob; [yaml.safe_load(open(f)) for f in glob.glob('.github/workflows/*.yml')]"` → no error. (ruamel is available; `yaml.safe_load` via PyYAML — add `pyyaml` to test extra if missing, or use ruamel.)

- [ ] **Step 6: Commit** — `git commit -am "add CI workflows"`.

---

### Task 11: README.md + CONTRIBUTING.md, full-suite verification

**Files:**
- Modify: `README.md` (currently one line)
- Create: `CONTRIBUTING.md`

**Interfaces:**
- Consumes: everything above.

- [ ] **Step 1: Write `CONTRIBUTING.md`** — the content-creator workflow from finished file to merged PR: ask Zenodo for a record (or point at an existing one) → run `registry add-entry --record ID --prefix COURSE/SECTION` on your machine (own `HF_TOKEN`/login for mirroring, or `--no-mirror`) → branch, commit the registry diff, open PR → `pr.yml` runs validate + tests + changed-links → review → merge. Include the key-pattern rules and "entries are never deleted; deprecate instead".

- [ ] **Step 2: Write `README.md`** — purpose; the registry format (field table from SPEC.md); the five commands with example invocations; secrets (`HF_TOKEN` in repo secrets, dataset-write only, `release.yml` only; forks get none); how to cut a release (`registry publish --dry-run`, then push tag `YYYY.N` → `release.yml` publishes); how course repos reuse `check-notebooks.yml`.

- [ ] **Step 3: Full verification**

```bash
uv run ruff check .
uv run pytest -v                      # all offline, no network/token
uv run registry validate              # exit 0 on the sample registry
```
Expected: ruff clean, all tests pass, validate OK.

- [ ] **Step 4: Commit** — `git commit -am "add README and CONTRIBUTING"`.

- [ ] **Step 5: Push and open the PR**

```bash
git push -u origin registry-tools
gh pr create --title "Registry format, CLI tools and CI" --body "…"
```
PR body links the design doc and lists the done-when checklist from the spec, marking the owner-side items (HF_TOKEN, pilot record, first tag) as pending.

---

## Zenodo API (verified 2026-12-30, recorded as fixture)

From `GET https://zenodo.org/api/records/21364415` (a real Neuromatch-community record):
- Published check: top-level `status == "published"` (`state == "done"`).
- `doi`, `recid` at top level; `metadata.title`; `metadata.license.id` is **lowercase** (`cc-by-4.0`) → `spdx_license()` maps to `CC-BY-4.0`.
- Community membership: `metadata.communities: [{"id": "neuromatch"}, …]`.
- Files: `files: [{"key", "size", "checksum": "md5:<hex>", "links": {"self": …}}]`.
- Download link form (spec): `https://zenodo.org/records/{recid}/files/{key}?download=1`.