"""Read a published Zenodo record from the public API.

Field names verified against `GET /api/records/{id}` on 2026-12-30 (see
SPEC.md "Zenodo API"): top-level `recid`, `doi`, `status`; `metadata.title`,
`metadata.license.id` (lowercase), `metadata.communities[].id`; and
`files[].{key, size, checksum}` where checksum is `"md5:<hex>"`.
"""

from dataclasses import dataclass, field

import requests

ZENODO_API = "https://zenodo.org"

# The Neuromatch Academy community slug; warning-only in add-entry.
NEUMATCH_COMMUNITY = "neuromatchacademy"


class ZenodoError(Exception):
    """A Zenodo record could not be read or is not usable."""


@dataclass(frozen=True)
class ZenodoFile:
    """One file in a Zenodo record."""

    key: str
    size: int
    md5: str
    download_url: str


@dataclass(frozen=True)
class ZenodoRecord:
    """A parsed Zenodo record."""

    recid: int
    doi: str
    published: bool
    title: str
    license_id: str
    communities: list[str] = field(default_factory=list)
    files: list[ZenodoFile] = field(default_factory=list)

    def file(self, key: str) -> ZenodoFile | None:
        """Return the file with this key, or None."""
        for f in self.files:
            if f.key == key:
                return f
        return None

    def in_community(self, slug: str) -> bool:
        """Whether the record belongs to the community with this slug."""
        return slug in self.communities


def fetch_record(record_id: int, session: requests.Session | None = None) -> ZenodoRecord:
    """Fetch a record from Zenodo's public API; raises ZenodoError on failure."""
    sess = session or requests.Session()
    url = f"{ZENODO_API}/api/records/{record_id}"
    try:
        response = sess.get(url, timeout=30)
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise ZenodoError(f"cannot read record {record_id} from Zenodo: {exc}") from exc

    metadata = data.get("metadata") or {}
    license_id = (metadata.get("license") or {}).get("id") or ""
    communities = [c.get("id", "") for c in metadata.get("communities") or [] if c.get("id")]

    files = []
    for f in data.get("files") or []:
        checksum = f.get("checksum") or ""
        md5 = checksum.split(":", 1)[1] if checksum.startswith("md5:") else checksum
        files.append(
            ZenodoFile(
                key=f["key"],
                size=f.get("size", 0),
                md5=md5,
                download_url=f"{ZENODO_API}/records/{record_id}/files/{f['key']}?download=1",
            )
        )

    status = data.get("status")
    if status != "published":
        raise ZenodoError(f"record {record_id} is not published (status: {status!r})")

    return ZenodoRecord(
        recid=int(data["recid"]),
        doi=data.get("doi") or metadata.get("doi") or "",
        published=True,
        title=metadata.get("title") or "",
        license_id=license_id,
        communities=communities,
        files=files,
    )


def spdx_license(zenodo_id: str) -> str:
    """Map a Zenodo license id (lowercase) to its SPDX identifier."""
    return zenodo_id.upper()
