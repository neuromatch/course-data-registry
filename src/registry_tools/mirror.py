"""Mirror course files into the Hugging Face dataset repository.

Only the seam is implemented here: upload a file, list tags, create a tag.
Tests monkeypatch `HfApi`; CI and `publish` use the real one with `HF_TOKEN`.
"""

from pathlib import Path

from huggingface_hub import HfApi

HF_DATASET_REPO = "neuromatch/course-data"


class MirrorError(Exception):
    """A mirror operation failed."""


class Mirror:
    """Talks to one Hugging Face dataset repository."""

    def __init__(self, repo_id: str = HF_DATASET_REPO, token: str | None = None):
        self.repo_id = repo_id
        self._api = HfApi(token=token)

    def upload(self, local_path: Path, path_in_repo: str) -> str:
        """Upload a local file; returns the commit oid."""
        info = self._api.upload_file(
            path_or_fileobj=str(local_path),
            path_in_repo=path_in_repo,
            repo_id=self.repo_id,
            repo_type="dataset",
        )
        return info.oid

    def list_tags(self) -> list[str]:
        """All tags on the dataset repository."""
        return [tag.tag for tag in self._api.list_tags(self.repo_id, repo_type="dataset")]

    def create_tag(self, tag: str, revision: str) -> None:
        """Create a tag at a revision; raises MirrorError if the tag exists."""
        if tag in self.list_tags():
            raise MirrorError(f"tag {tag!r} already exists on {self.repo_id}")
        self._api.create_tag(self.repo_id, tag=tag, revision=revision, repo_type="dataset")
