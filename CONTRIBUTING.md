# Contributing course data

This guide takes a content creator from a finished file to a merged pull
request. No Python experience needed beyond copy-pasting commands.

## What you need once

- **Python 3.11+** and **uv** (https://docs.astral.sh/uv/).
- Clone the repo and install it:

  ```bash
  git clone https://github.com/neuromatch/course-data-registry.git
  cd course-data-registry
  uv sync
  ```

- **A Hugging Face account** with write access to the `neuromatch/course-data`
  dataset. `add-entry` mirrors every file there, so log in once:

  ```bash
  uv run hf auth login        # or: export HF_TOKEN=...
  ```

  You can skip the mirror with `--no-mirror` and add the Hugging Face URL
  yourself later; the Zenodo link works either way.

## The workflow

1. **Have the file ready.** Deposit it on Zenodo and publish the record
   (a draft is not enough — `add-entry` fails on unpublished records). If
   the record belongs to the `neuromatchacademy` community, even better;
   otherwise you'll get a warning, not an error.

2. **Create a branch:**

   ```bash
   git checkout -b add-<course>-<section>-<thing>
   ```

3. **Add the entry.** For a record with one file:

   ```bash
   uv run registry add-entry --record 1234567 --prefix cn/w1d2
   ```

   For a multi-file record, pick what you need and name the notebooks that
   use it:

   ```bash
   uv run registry add-entry --record 1234567 --prefix cn/w1d2 \
     --files example_spikes.npz --used-by W1D2_Tutorial1
   ```

   What happens: the file is streamed from Zenodo (MD5 checked), its
   SHA-256 computed, it is mirrored to the Hugging Face dataset, and an
   entry is written to `registry.yaml`. If the key already exists with the
   same SHA-256, nothing changes and the tool says so; with a different
   SHA-256, the entry is replaced (your `used_by` and `source` are kept).

4. **Read the diff.** `git diff registry.yaml` should show only your new
   entry (or the replacement). Keys are sorted automatically; other entries
   are untouched, byte for byte.

5. **Commit and open a pull request:**

   ```bash
   git commit -am "Add <course>/<section>/<file>"
   git push -u origin HEAD
   gh pr create --fill
   ```

6. **CI does the rest.** `pr.yml` validates the registry, runs the test
   suite, and downloads every link that changed since `main`, checking each
   SHA-256 in full. A reviewer merges when it's green.

## Rules worth knowing

- **Keys are `course/section/file`.** Course and section are lowercase
  letters, digits and hyphens (`cn`, `comp-neuro`, `w1d2`, `projects`); the
  file name may also use `_` and `.`. A key is never reused for different
  content.
- **Entries are never deleted.** To retire a file, set `status: deprecated`
  (and keep its licence); notebooks then warn instead of failing.
- **Licence is required** for every active entry (SPDX identifier, e.g.
  `CC-BY-4.0`).
- **`urls` is ordered by preference**, usually Zenodo first, then the
  Hugging Face mirror. `add-entry` writes both.

## Troubleshooting

- *"record not published"* — publish the Zenodo record, then re-run.
- *"HF_TOKEN is required to mirror files"* — run `uv run hf auth login`,
  or pass `--no-mirror`.
- *Link check failed in CI* — the download's SHA-256 didn't match, or a URL
  404s. Re-run `add-entry`; if the file changed on Zenodo, the entry is
  replaced.