# course-data-registry — design

Date: 2026-12-30 · Status: approved (with one change: Python 3.14, not 3.11)

## Intent and why

The Neuromatch Academy courses ship data files (`.npz`, PDFs, archives) that
notebooks fetch at runtime. Today every course repo wires up its own download
links, which rot. This repo becomes the single source of truth: `registry.yaml`
lists every course file with its checksums and download links, and tooling + CI
keep it correct. A separate package (`nma-data`, other repo) serves the data to
learners from this registry.

This repo does **not** serve data to learners, publish to Zenodo, or edit
notebooks.

## Goals / non-goals

Goals:
- A versioned registry format (schema_version 1) encoded by a JSON Schema that
  both repos build against.
- A `registry` CLI: `validate`, `add-entry`, `check-links`, `check-notebooks`,
  `publish`. Exit 0 on success, 1 on any failure, one line per problem naming
  the entry key.
- Four GitHub Actions workflows: `pr.yml`, `weekly.yml`, `release.yml`,
  `check-notebooks.yml` (reusable via `workflow_call`).
- Offline test suite (recorded fixtures, mocked HF client, local file server).
- `CONTRIBUTING.md` and `README.md`.
- The spec committed as `SPEC.md` at the repo root.

Non-goals / anti-goals:
- Publishing to Zenodo, tagging registry releases from the CLI beyond
  `publish --tag`, the learner package.
- Agents choosing names, rotating tokens, or changing the registry format.
- Serving data over HTTP from this repo.

## Constraints

- Python **3.14** (upgrade from the spec's 3.11, per owner), pinned via
  `.tool-versions` exactly like `neuromatch/course-kit` (which pins
  `python 3.14` + `uv 0.13.4` there); `requires-python >= 3.11` in pyproject
  as the minimum, matching the kit's pattern of a floor below the pin.
- Dependencies: `ruamel.yaml`, `jsonschema`, `requests`, `huggingface_hub`.
- Registry format is fixed by the shared contract tab in SPEC.md. Neither agent
  changes it without owner approval.
- Keys under `files` are sorted; releases are git tags `YYYY.N`, never moved.
- `add-entry` never holds a >5 GB file in memory (streaming download).
- `ruamel.yaml` round-trip: untouched entries stay byte-for-byte identical.
- Zenodo API field names were "from memory" in the spec — verified against
  current docs and a recorded real response, stored as a test fixture.

## Approaches considered

1. **One package `registry-tools` installing a `registry` console script**
   (the spec's layout). Chosen: the five subcommands share the model/loader,
   and a single install is what CI and contributors need.
2. Schema-only repo, tools living in each course repo. Rejected: duplicates the
   loader and validator across course repos, and `add-entry`'s Zenodo/HF logic
   has no natural home.
3. JSON registry instead of YAML. Rejected by the shared contract: YAML keeps
   hand-edited entries readable and lets ruamel preserve untouched bytes.

## How it gets built (my calls)

- **Duplicate-key detection**: ruamel's default mapping keeps the last key. A
  custom `SafeConstructor`/loader subclass raises on duplicate keys during
  `validate`; the lenient loader is used elsewhere.
- **Sort-stable save**: load with `rt = RoundTripRepresenter`/`ruamel.yaml`
  round-trip, sort `files` keys on save, and only rewrite changed entries —
  verified by a test that diffs an untouched registry byte-for-byte.
- **Field rules beyond JSON Schema** (key pattern, sortedness, unique URLs,
  active⇒licence, sha256 hex, unpack enum, doi shape) live in `model.py` as
  explicit checks so error messages name the key, not just a JSON pointer.
- **Zenodo client**: thin `requests` wrapper; `add-entry` streams to a temp
  file, verifies Zenodo's MD5, computes SHA-256. Real recorded record JSON and
  file metadata become `tests/fixtures/`.
- **HF mirror**: `huggingface_hub` `HfApi`/`upload_file` behind a small
  `mirror.py` seam so tests mock one object.
- **Link checks**: `links.py` with injectable session/clock; tests run against
  `http.server` in a thread (200, 301→200, 404, 429-then-200, wrong checksum).
  Rate limit: per-host token bucket, 1 req/s, injectable for tests.
- **Notebooks**: `nbformat`-free scan — parse `.ipynb` JSON for code cells and
  `.py` via `ast`, matching `fetch("...")`, `fetch('...')`,
  `nma_data.fetch(...)` with string-literal args; non-literal calls warn.
- **`--registry REF`** in check-notebooks: `git show REF:registry.yaml` or a
  URL fetch, then validate through the same model.
- **publish**: validate → upload `registry.yaml` to the HF dataset root →
  create tag `TAG` on that commit; fail if the tag exists; `--dry-run` needs
  no token.
- **Workflows** exactly as tabulated in the spec; `check-notebooks.yml` is
  `workflow_call` and checks the caller's pinned release. Fork PRs get no
  secrets (`pull_request` trigger, not `pull_request_target`).
- **Branch/PR flow**: build on `registry-tools` branch, one PR for review.
  TDD throughout; `SPEC.md` and the design doc committed with it.
- **Repo conventions follow `neuromatch/course-kit`**: hatchling build backend,
  `uv` + committed `uv.lock`, `[project.scripts] registry = ...`, a
  `.tool-versions` file (python 3.14, uv), and ruff with the kit's config
  (line-length 120, `target-version = "py311"`, E/F/W/I/B/UP + D100–D103
  docstrings). No release-please — releases here are manual `YYYY.N` tags.

## What's left to the builder

- Exact Zenodo response parsing (fixture-driven), error message wording,
  report table formatting for `check-links --report`, and the sample
  `registry.yaml`'s two entries (real pilot record when available, otherwise
  fixtures that pass `validate`).
- Owner-side tasks before the pilot: HF org + `course-data` dataset +
  `HF_TOKEN` secret, Zenodo account/community, pilot record, PyPI trusted
  publishing. Not blocking this build.