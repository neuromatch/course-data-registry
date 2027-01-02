# course-data-registry

Every course file Neuromatch teaches from — data, figures, notebooks'
inputs — listed once here with its download links, checksums and licence.
The registry is `registry.yaml`; this repo holds the schema, the `registry`
command that maintains it, and the CI that keeps it true. Serving data to
learners is the learner package's job (`nma-data`), not this repo's.

The format is a shared contract between this repo and `nma-data`: neither
changes it without an owner's approval. The full spec lives in
[SPEC.md](SPEC.md).

## The format

```yaml
schema_version: 1
files:
  cn/w1d2/example_spikes.npz:      # course/section/file, kept sorted
    sha256: 3f5a9c…                # 64 lowercase hex characters
    urls:                          # https links, in order of preference
      - https://zenodo.org/records/1234567/files/example_spikes.npz?download=1
      - https://huggingface.co/datasets/neuromatch/course-data/resolve/<commit>/cn/w1d2/example_spikes.npz
    doi: 10.5281/zenodo.1234567
    licence: CC-BY-4.0             # SPDX; required when active
    source: Original paper or dataset this came from
    unpack: none                   # none | zip | tar
    used_by: [W1D2_Tutorial1]
    status: active                 # active | deprecated; never deleted
```

| Field | Required | Rule |
|-------|----------|------|
| `schema_version` | Yes | Integer, currently 1 |
| Key under `files` | Yes | `course/section/file`; course/section lowercase alphanumerics and hyphens, file name also `.` and `_`; never reused for different content |
| `sha256` | Yes | 64 lowercase hex characters |
| `urls` | Yes | One or more https links, no duplicates, ordered by preference |
| `doi` | No | e.g. `10.5281/zenodo.1234567` |
| `licence` | Yes when active | SPDX identifier, e.g. `CC-BY-4.0` |
| `source` | No | Free text naming the original data |
| `unpack` | No (default `none`) | `none`, `zip` or `tar` |
| `used_by` | No | Notebook names |
| `status` | Yes | `active` or `deprecated`; entries are never deleted |

Keys under `files` are kept sorted, which keeps pull requests small and
conflicts rare.

## Commands

Install with [uv](https://docs.astral.sh/uv/): `uv sync`. Every subcommand
exits 0 on success, 1 on failure, printing one line per problem that names
the entry's key.

### `registry validate [PATH]`

Checks `registry.yaml` (default `./registry.yaml`) against
`schema/registry.schema.json` and every field rule: duplicates, sort order,
active entries without a licence.

```bash
uv run registry validate
```

### `registry add-entry`

Turns a published Zenodo record into registry entries: streams each file
from Zenodo (MD5 checked, SHA-256 computed), mirrors it to the Hugging
Face dataset `neuromatch/course-data`, and writes the entry. See
[CONTRIBUTING.md](CONTRIBUTING.md) for the full workflow.

```bash
uv run registry add-entry --record 1234567 --prefix cn/w1d2 \
  --files example_spikes.npz --used-by W1D2_Tutorial1
uv run registry add-entry --record 1234567 --prefix cn/w1d3 --no-mirror
```

### `registry check-links [--changed BASE_REF] [--report PATH]`

Quick mode HEAD-checks every link (30 s timeout, 3 retries with backoff,
≤1 request/second per host). `--changed BASE_REF` instead downloads every
entry added or changed since that git ref in full and verifies its
SHA-256. `--report PATH` writes a Markdown report.

```bash
uv run registry check-links
uv run registry check-links --changed origin/main
```

### `registry check-notebooks PATH... [--registry REF]`

Scans `.ipynb` code cells and `.py` files for `fetch("...")` /
`nma_data.fetch("...")` string literals and fails on names missing from the
registry; warns on deprecated and non-literal calls. `--registry` takes a
file, a git ref, or an https URL, so a course repo checks against its own
pinned release.

```bash
uv run registry check-notebooks notebooks/ --registry HEAD
```

### `registry publish --tag TAG [--dry-run]`

Validates the registry, uploads `registry.yaml` to the root of the Hugging
Face dataset, and tags that commit `TAG` (`YYYY.N`, e.g. `2027.1`). Fails
if the tag already exists — release tags never move. `--dry-run` needs no
token.

```bash
uv run registry publish --dry-run --tag 2027.1
```

## CI and secrets

| Workflow | Runs on | Does |
|----------|---------|------|
| `pr.yml` | Every pull request | validate, unit tests, `check-links --changed origin/main`, plus a self-test of `check-notebooks.yml` |
| `weekly.yml` | Mondays 09:00 UTC, or by hand | full `check-links`; on failure opens/updates one issue labelled `broken-link` |
| `release.yml` | A pushed `YYYY.N` tag, or by hand | validate, then `publish --tag` (hand runs use `--dry-run`) |
| `check-notebooks.yml` | Called by course repos | `check-notebooks` on the caller's paths, against the caller's pinned registry |

One secret: **`HF_TOKEN`** — a Hugging Face token that writes to the
`neuromatch/course-data` dataset and nothing else. Only `release.yml` uses
it; pull requests from forks get no secrets at all. Content creators run
`add-entry` on their own machines with their own login (or `--no-mirror`).

## Cutting a release

1. Rehearse: `uv run registry publish --dry-run --tag 2027.1` (no token
   needed), or dispatch `release.yml` with the tag as input.
2. Push the tag: `git tag 2027.1 && git push origin 2027.1`.
3. `release.yml` validates, uploads `registry.yaml` to the dataset, and
   creates the tag on that commit. Tags never move; to fix a mistake, cut
   the next one.

## Using it from a course repo

Course repos call the reusable workflow, pinned to the release they teach
from:

```yaml
jobs:
  check-data:
    uses: neuromatch/course-data-registry/.github/workflows/check-notebooks.yml@main
    with:
      registry: "2027.1"   # or HEAD, a URL, or a path
      paths: notebooks
```

## Development

- Python 3.11+ (this repo runs 3.14, pinned in `.tool-versions`),
  dependencies: `ruamel.yaml`, `jsonschema`, `requests`, `huggingface_hub`.
- `uv run pytest` — the whole suite runs offline (recorded Zenodo record,
  mocked Hugging Face client, a local file server for link checks); no test
  needs a token or network access.
- `uv run ruff check .` — lint.
- The JSON Schema ships inside the installed package (`force-include`), so
  a non-editable install validates too.