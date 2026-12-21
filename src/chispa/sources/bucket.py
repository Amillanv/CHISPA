"""The public bucket that holds a copy of all raw files, and the sealed reference folder.

The sources are slow, have gaps and can change. The bucket gives each person the same raw files.
A person reads the bucket with no key. Only a person with a Google login that has
write access can add files. A file in the bucket is never changed.
"""

import base64
import hashlib
from pathlib import Path
from urllib.parse import quote

import google.auth
import requests
from google.auth.transport.requests import AuthorizedSession

from chispa import config

API = "https://storage.googleapis.com"
PREFIX = "raw/"  # The folder in the bucket that is a copy of the local raw folder.
# The folder in the bucket with the reference folder of `chispa verify` and the anchor of its
# seals, by the name of the local folder of each.
REFERENCE = "reference/"
REFERENCE_PARTS = ("folder/", "anchor/")
WRITE_SCOPE = "https://www.googleapis.com/auth/devstorage.read_write"


def list_objects(prefix: str = PREFIX) -> dict[str, dict]:
    """Return each raw file in the bucket: path below the raw folder -> its size, MD5, CRC32C
    and generation. A raw file never changes, thus each object has one generation. With a
    different prefix, each file below that folder of the bucket."""
    objects, page = {}, None
    while True:
        answer = requests.get(
            f"{API}/storage/v1/b/{config.BUCKET}/o",
            params={
                "prefix": prefix,
                "pageToken": page,
                "fields": "items(name,size,md5Hash,crc32c,generation),nextPageToken",
            },
            timeout=60,
        )
        answer.raise_for_status()
        body = answer.json()
        for item in body.get("items", []):
            objects[item["name"].removeprefix(prefix)] = item
        page = body.get("nextPageToken")
        if not page:
            return objects


def pull(raw_dir: Path) -> int:
    """Download each bucket file that is absent from the local raw folder. Return the count."""
    absent = {name: item for name, item in list_objects().items() if not (raw_dir / name).exists()}
    for name, item in absent.items():
        _download(name, item, raw_dir / name)
    return len(absent)


def pull_reference(folder: Path, anchor: Path) -> int:
    """Download each file of the reference folder and of its anchor that is absent here, and
    return the count. The download compares only the bytes with the bucket: the seal says if a
    file is a file that the owner approved (`trust/seal.py`)."""
    found = sorted(list_objects(REFERENCE).items())
    places, count = dict(zip(REFERENCE_PARTS, (folder, anchor), strict=True)), 0
    # Each name first: a bad name stops the download before a file comes.
    paths = {name: _place(name, places) for name, _ in found}
    for name, item in found:
        if not paths[name].exists():
            _download(name, item, paths[name], REFERENCE)
            count += 1
    return count


def _place(name: str, places: dict[str, Path]) -> Path:
    """Return the local path of one name of the reference in the bucket. Raise `RuntimeError`
    for a name that is not a file below one of the two folders. A name with an empty part, as
    `folder//x`, is such a name: the path of `/x` starts at the root of the disk."""
    parts = name.split("/")
    if name.startswith(REFERENCE_PARTS) and "" not in parts and ".." not in parts:
        root = places[parts[0] + "/"]
        path = root.joinpath(*parts[1:])
        if root.resolve() in path.resolve().parents:
            return path
    raise RuntimeError(f"The bucket has the name {name!r} in {REFERENCE}: do not use it.")


def _download(name: str, item: dict, path: Path, prefix: str = PREFIX) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    digest = hashlib.md5()
    with requests.get(
        f"{API}/{config.BUCKET}/{quote(prefix + name)}", stream=True, timeout=300
    ) as answer:
        answer.raise_for_status()
        with part.open("wb") as file:
            for chunk in answer.iter_content(chunk_size=1 << 20):
                file.write(chunk)
                digest.update(chunk)
    # A large file can have no md5 in the bucket. Then we compare only the size.
    expected = item.get("md5Hash", base64.b64encode(digest.digest()).decode())
    if part.stat().st_size != int(item["size"]) or base64.b64decode(expected) != digest.digest():
        raise RuntimeError(f"The download of {name} is not the same as the bucket file.")
    part.rename(path)


def source_files(raw_dir: Path, folder: str) -> list[Path]:
    """Return the raw files of one source folder."""
    # A name that ends in `.part` is a download in progress. It is not a raw file yet.
    files = sorted((raw_dir / folder).rglob("*"))
    return [path for path in files if path.is_file() and path.suffix != ".part"]


def push(raw_dir: Path, files: list[Path]) -> int:
    """Upload each of these raw files that is absent from the bucket. Return the count.

    This needs a Google login with write access to the bucket. README.md gives the setup.
    """
    credentials, _ = google.auth.default(scopes=[WRITE_SCOPE])
    session = AuthorizedSession(credentials)
    present = list_objects()
    absent = [path for path in files if path.relative_to(raw_dir).as_posix() not in present]
    for path in absent:
        name = PREFIX + path.relative_to(raw_dir).as_posix()
        with path.open("rb") as file:
            # `ifGenerationMatch=0` makes the upload fail if the file exists.
            # Raw files never change.
            answer = session.post(
                f"{API}/upload/storage/v1/b/{config.BUCKET}/o",
                params={"uploadType": "media", "name": name, "ifGenerationMatch": 0},
                data=file,
                timeout=1800,
            )
        if answer.status_code != 200:
            raise RuntimeError(f"Upload of {name} failed: HTTP {answer.status_code}.")
    return len(absent)
