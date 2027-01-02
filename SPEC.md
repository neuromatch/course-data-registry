# course-data-registry — spec

Build order (from the build spec): settle names → registry format → package
and registry tools in parallel → pilot end to end. The registry format goes
first because it's the only thing both builds share.

This repo is `course-data-registry`. The learner package is `nma-data`
(separate repo). Neither changes the shared contract below without a
person's approval.

## How agents work

- In a branch, opening pull requests that a person reviews and merges.
- Tests run offline, with recorded fixtures and a local file server. Only
  CI's link checks touch the network.
- Anything marked "from memory" in a spec, such as Zenodo's API field names,
  is checked against the current documentation before coding, and recorded
  as a fixture.
- When a spec is unclear, the agent asks rather than guesses, and the answer
  goes back into the spec.

Agents must not:

- Change the registry format
- Publish to Zenodo, publish a package release, or push a registry release tag
- Create, read out or rotate tokens
- Choose any name still marked "to be decided"

## The shared contract: registry format

```yaml
schema_version: 1
files:
  cn/w1d2/example_spikes.npz:
    sha256: 3f5a9c…                      # 64 hex characters
    urls:
      - https://zenodo.org/records/1234567/files/example_spikes.npz?download=1
      - https://huggingface.co/datasets/<org>/course-data/resolve/<commit>/cn/w1d2/example_spikes.npz
    doi: 10.5281/zenodo.1234567
    licence: CC-BY-4.0
    source: Original paper or dataset this came from
    unpack: none
    used_by: [W1D2_Tutorial1]
    status: active
```

| Field | Required | Rule |
|-------|----------|------|
| `schema_version` | Yes | Integer, currently 1. The package refuses a version newer than it supports |
| Key under `files` | Yes | `course/section/file`. Course and section use lowercase letters, digits and hyphens (section is a day such as `w1d2`, or `projects`). The file name uses letters, digits, `.`, `_` and `-`. Never reused for different content |
| `sha256` | Yes | 64 lowercase hex characters |
| `urls` | Yes | One or more https links, no duplicates, in order of preference |
| `doi` | No | A DOI such as `10.5281/zenodo.1234567` |
| `licence` | Yes when active | An SPDX identifier such as `CC-BY-4.0` |
| `source` | No | Free text naming the original data |
| `unpack` | No (default `none`) | `none`, `zip` or `tar` |
| `used_by` | No | Notebook names |
| `status` | Yes | `active` or `deprecated`. Entries are never deleted |

Keys under `files` are kept sorted, which keeps pull requests small and
conflicts rare. Releases are git tags named `YYYY.N`, such as `2027.1`, and
are never moved once pushed.

## Registry repo spec

### Purpose and scope

This repo holds `registry.yaml`, the list of every course file and its
download links, plus the tools and CI that keep it correct. People add
files; the tools check them. Nothing here serves data to learners: that is
the package's job.

- **In scope:** the JSON Schema, a `registry` command with five
  subcommands, four GitHub Actions workflows (one reusable by course repos),
  and `CONTRIBUTING.md` for content creators.
- **Out of scope:** publishing to Zenodo, editing course notebooks, and the
  learner package.

### Repo layout

```
course-data-registry/
  registry.yaml                  # the registry, schema_version 1
  schema/registry.schema.json    # JSON Schema for the format in the shared contract
  pyproject.toml                 # installs the `registry` command
  src/registry_tools/
    cli.py                       # entry point: registry <subcommand>
    model.py                     # load, validate, sort and save registry.yaml
    zenodo.py                    # read a published record
    mirror.py                    # upload to the Hugging Face dataset
    links.py                     # quick and full link checks
    notebooks.py                 # find fetch("...") names in notebooks
  tests/
    fixtures/                    # a recorded Zenodo record, test files, notebooks
  .github/workflows/
    pr.yml  weekly.yml  release.yml  check-notebooks.yml
  CONTRIBUTING.md                # the content creator workflow
  README.md
```

Python 3.11+. Dependencies: `ruamel.yaml` (saves the file without
reformatting untouched entries), `jsonschema`, `requests` and
`huggingface_hub`.

### Commands and acceptance criteria

Every subcommand exits 0 on success and 1 on any failure, and prints one
line per problem, naming the entry's key.

#### `registry validate [PATH]`

- Checks the file against the schema and every field rule in the shared
  contract.
- Also fails on unsorted keys, duplicate keys (the loader must catch these,
  since plain YAML keeps the last one), and an active entry with no licence.
- Runs offline, in under 5 seconds for 5,000 entries.

#### `registry add-entry --record ID --prefix COURSE/SECTION [--files NAME,...] [--used-by NB,...] [--no-mirror]`

1. Reads the record from Zenodo's public API. It fails if the record isn't
   published, and warns if it isn't in the Neuromatch Academy community.
2. For each file (or only those in `--files`), it streams the download to
   disk, checks Zenodo's MD5 and computes the SHA-256. Files over 5 GB must
   never be held in memory.
3. Unless `--no-mirror` is set, it uploads each file to the Hugging Face
   dataset at the path equal to its key, using `HF_TOKEN`, and keeps the
   commit id.
4. It writes each entry. `urls` holds the Zenodo link
   (`https://zenodo.org/records/{id}/files/{name}?download=1`), then the
   Hugging Face link pinned to the commit. `doi` and `licence` come from the
   record. `unpack` comes from the extension: `.zip` gives `zip`; `.tar`,
   `.tar.gz` and `.tgz` give `tar`; anything else gives `none`. `status` is
   `active`.
5. If the key already exists with the same SHA-256, nothing changes and it
   says so. With a different SHA-256, it replaces `sha256` and `urls`, keeps
   `used_by` and `source`, and prints the old and new values.
6. It saves the registry sorted, leaving other entries byte-for-byte
   unchanged. It does not commit; it prints the next steps (branch, commit,
   pull request).

Zenodo's API field names were written from memory. See "Zenodo API" below
for the verified names; a real response is recorded as the test fixture.

#### `registry check-links [--changed BASE_REF] [--report PATH]`

- Default (quick): a HEAD request to every link, following redirects, or a
  GET for one byte when HEAD is refused. 30-second timeout, 3 retries with
  backoff, and at most 1 request per second per host so we don't trip
  Zenodo's rate limit.
- `--changed BASE_REF` (full): only entries added or changed since that git
  ref. It downloads each link in full and checks the SHA-256.
- Writes a Markdown report with key, link, status and error.

#### `registry check-notebooks PATH... [--registry REF]`

- Scans `.ipynb` code cells and `.py` files for `fetch("...")`,
  `fetch('...')` and `nma_data.fetch(...)` called with a string literal.
- Fails on names missing from the registry. Warns on deprecated names, and
  on fetch calls whose name isn't a literal.
- `--registry` takes a git ref or URL of `registry.yaml`, so a course repo
  checks against its own pinned release.

#### `registry publish --tag TAG`

- Validates the registry, uploads `registry.yaml` to the root of the
  Hugging Face dataset, and creates the tag `TAG` on that commit.
- Fails if `TAG` already exists on Hugging Face, because release tags never
  move. With `--dry-run`, it validates and prints what it would upload, and
  needs no token.

### CI workflows and secrets

| Workflow | Runs on | Does |
|----------|---------|------|
| `pr.yml` | Every pull request | validate, unit tests, then `check-links --changed origin/main` |
| `weekly.yml` | Mondays 09:00 UTC, and by hand | `check-links`. On failure, opens or updates one issue labelled `broken-link` with the report |
| `release.yml` | A pushed tag matching `YYYY.N` | validate, then `publish --tag` with `HF_TOKEN` |
| `check-notebooks.yml` | Called by course repos (`workflow_call`) | `check-notebooks` on the caller's notebooks, against the caller's pinned release |

- `HF_TOKEN` writes to the Hugging Face dataset only, and only
  `release.yml` gets it. People run `add-entry` on their own machines with
  their own copy.
- Pull requests from forks get no secrets.
- `main` requires a green `pr.yml` and one approving review.

### Tests and done when

Tests use pytest and run offline: a recorded Zenodo record, a mocked
Hugging Face client, a local file server for link checks (including a 404, a
429 and a file with the wrong checksum), and sample notebooks.

- [ ] `registry.yaml` with `schema_version: 1` and two sample entries passes
      validate.
- [ ] All five subcommands work, with offline tests covering each rule above.
      No test needs a token or network access.
- [ ] `add-entry` against the recorded Zenodo fixture, with Hugging Face
      mocked, writes entries that pass validate.
- [ ] `pr.yml` and `check-notebooks.yml` run green on a test pull request;
      `release.yml` runs green with `publish --dry-run`.
- [ ] `CONTRIBUTING.md` takes a content creator from a finished file to a
      merged pull request.
- [ ] `README.md` covers the format, the commands, the secrets you need to
      add, and how to cut a release.

The owner adds `HF_TOKEN`, runs `add-entry` on the real pilot record and
pushes the first release tag.

## Zenodo API (verified 2026-12-30, recorded as fixture)

Verified against `GET https://zenodo.org/api/records/21364415` (a real
Neuromatch-community record); the response is recorded as
`tests/fixtures/zenodo_record.json`:

- Published check: top-level `status == "published"` (a draft has
  `"draft"`; `state == "done"` for finished deposits).
- `doi` and `recid` at top level; `metadata.title`;
  `metadata.license.id` is **lowercase** (`cc-by-4.0`), so the tool
  normalizes it to the SPDX form `CC-BY-4.0`.
- Community membership: `metadata.communities: [{"id": "neuromatch"}, …]`.
- Files: `files: [{"key", "size", "checksum": "md5:<hex>",
  "links": {"self": …}}]`.
- Download link form:
  `https://zenodo.org/records/{recid}/files/{key}?download=1`.