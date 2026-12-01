"""The trusted manifest of the raw files, and a safe read of the raw folder.

A manifest lists each raw file with its size and its SHA-256. A person makes it, and keeps it and
its approval record outside the repository. This module does a check of the form of a manifest,
walks the raw folder with no symlink, and finds a file that changes or is replaced during a read.
It writes no file. It is not proof against a person who controls the computer: it shows a change.
"""

import hashlib
import json
import os
import re
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

HEX = re.compile(r"[0-9a-f]{64}")
# The keys of a manifest of each schema. Schema 1 is the form of the first manifest.
TOP_KEYS = {"schema_version", "created_at", "repository", "commit", "dataset_path", "algorithm",
            "file_count", "total_bytes", "files"}  # fmt: skip
KEYS = {1: TOP_KEYS, 2: TOP_KEYS | {"parent_sha256", "approved_changes"}}
FILE_KEYS = {1: {"path", "bytes", "sha256"}, 2: {"path", "bytes", "sha256", "scans"}}
CHANGE_KEYS = {"path", "old_sha256", "new_sha256", "reason", "evidence"}
# Read only. Do not follow a symlink. Do not wait on a special file that took the place of a file.
READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0)
FOLDER = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)


class ManifestError(ValueError):
    """The manifest or the raw folder is not valid: the check cannot use it."""


class Changed(OSError):
    """A file changed, was replaced, or could not be read during the check."""


FAIL, REVIEW, INFO = "fail", "review", "info"  # The levels of a finding.


@dataclass(frozen=True, order=True)
class Finding:
    """One result of the check. `area` is integrity, structure, consistency or bucket."""

    area: str
    path: str
    level: str
    text: str


@dataclass(frozen=True)
class Manifest:
    """A manifest that passed the check of its form."""

    path: Path
    sha256: str
    schema: int
    created_at: datetime
    files: dict[str, dict]
    parent: str | None
    changes: list[dict]
    dataset_path: str | None


@dataclass
class Tree:
    """The regular files of the raw folder, its entries that are not safe, and its changes."""

    files: dict[str, os.stat_result] = field(default_factory=dict)
    unsafe: dict[str, str] = field(default_factory=dict)
    changed: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Check:
    """What each step of the check reads: the raw folder, its files and the manifest."""

    root: Path
    manifest: Manifest
    tree: Tree


def safe_name(name: object) -> bool:
    """Return True for a normal relative path with "/" between its parts."""
    if not isinstance(name, str) or not name or "\\" in name or "\0" in name:
        return False
    return not name.startswith("/") and all(part not in ("", ".", "..") for part in name.split("/"))


def read_manifest(path: Path) -> Manifest:
    """Read a manifest and do a check of its form. Raise `ManifestError` if it is not valid."""
    try:
        data = read_bytes(path)
        body = json.loads(data)
    except (OSError, ValueError) as error:
        raise ManifestError(f"The manifest cannot be read: {error}") from None
    if not isinstance(body, dict) or body.get("schema_version") not in KEYS:
        raise ManifestError("The manifest has no schema_version 1 or 2.")
    schema = body["schema_version"]
    _need(
        set(body) <= KEYS[schema],
        f"The manifest has unknown keys: {sorted(set(body) - KEYS[schema])}.",
    )
    _need(body.get("algorithm") == "sha256", "The algorithm of the manifest is not sha256.")
    files = _files(body, schema)
    changes = _changes(body, files) if schema == 2 else []
    parent = body.get("parent_sha256")
    _need(
        schema == 1 or (isinstance(parent, str) and bool(HEX.fullmatch(parent))),
        "No parent_sha256.",
    )
    try:
        created = datetime.fromisoformat(body["created_at"])
    except (KeyError, TypeError, ValueError):
        raise ManifestError("The manifest has no valid created_at.") from None
    _need(created.utcoffset() is not None, "The created_at of the manifest has no time zone.")
    fingerprint = hashlib.sha256(data).hexdigest()
    return Manifest(
        path, fingerprint, schema, created, files, parent, changes, body.get("dataset_path")
    )


def _need(condition: bool, message: str) -> None:
    if not condition:
        raise ManifestError(message)


def _files(body: dict, schema: int) -> dict[str, dict]:
    entries = body.get("files")
    _need(isinstance(entries, list), "The manifest has no list of files.")
    files: dict[str, dict] = {}
    folded: set[str] = set()
    for entry in entries:
        _need(
            isinstance(entry, dict) and set(entry) >= {"path", "bytes", "sha256"},
            "A file entry is not complete.",
        )
        _need(set(entry) <= FILE_KEYS[schema], f"A file entry has unknown keys: {sorted(entry)}.")
        name, size, digest = entry["path"], entry["bytes"], entry["sha256"]
        _need(safe_name(name), f"The path {name!r} is not a safe relative path.")
        _need(type(size) is int and size >= 0, f"{name}: the size is not a whole number.")
        _need(
            isinstance(digest, str) and bool(HEX.fullmatch(digest)),
            f"{name}: the SHA-256 is not valid.",
        )
        scans = entry.get("scans", [])
        valid = isinstance(scans, list) and all(
            isinstance(one, str) and HEX.fullmatch(one) for one in scans
        )
        _need(valid, f"{name}: the scan digests are not valid.")
        _need(
            name not in files and name.casefold() not in folded,
            f"The path {name} is two times in the manifest.",
        )
        files[name] = entry
        folded.add(name.casefold())
    _need(body.get("file_count") == len(files), "The file_count is not the number of files.")
    _need(
        body.get("total_bytes") == sum(entry["bytes"] for entry in files.values()),
        "The total_bytes is not the sum.",
    )
    return files


def _changes(body: dict, files: dict[str, dict]) -> list[dict]:
    """Return the approved changes of a manifest of schema 2, after a check against its files."""
    changes = body.get("approved_changes")
    _need(isinstance(changes, list), "A manifest of schema 2 must have a list approved_changes.")
    for change in changes:
        _need(
            isinstance(change, dict) and set(change) == CHANGE_KEYS,
            "An approved change is not complete.",
        )
        _need(
            safe_name(change["path"]),
            f"The approved change of {change['path']!r} has no safe path.",
        )
        for key in ("old_sha256", "new_sha256"):
            value = change[key]
            _need(
                value is None or (isinstance(value, str) and bool(HEX.fullmatch(value))),
                f"{key} is not valid.",
            )
        for key in ("reason", "evidence"):
            _need(
                isinstance(change[key], str) and bool(change[key].strip()),
                f"An approved change has no {key}.",
            )
        entry = files.get(change["path"])
        now = entry["sha256"] if entry else None
        _need(
            change["new_sha256"] == now,
            f"The approved change of {change['path']} disagrees with its file entry.",
        )
    return changes


def find_parent(manifest: Manifest) -> str | None:
    """Return the name of the file in the folder of the manifest that is its parent, or None."""
    for path in sorted(manifest.path.parent.glob("*.json")):
        try:
            if hashlib.sha256(read_bytes(path)).hexdigest() == manifest.parent:
                return path.name
        except OSError:
            continue
    return None


def read_bytes(path: Path) -> bytes:
    """Return the content of one regular file, with no symlink."""
    found = os.lstat(path)
    if not stat.S_ISREG(found.st_mode):
        raise Changed(f"{path} is not a regular file.")
    with opened(path, found) as file:
        return file.read()


def walk(root: Path) -> Tree:
    """Return the files of the raw folder. The walk does not go into a symlink."""
    try:
        found = os.lstat(root)
    except OSError as error:
        raise ManifestError(f"The raw folder {root} cannot be read: {error.strerror}.") from None
    if not stat.S_ISDIR(found.st_mode):
        raise ManifestError(f"The raw folder {root} is not a folder. A symlink is not permitted.")
    tree = Tree()
    folder = os.open(root, FOLDER)
    try:
        _walk(folder, "", tree)
    finally:
        os.close(folder)
    return tree


def _walk(folder: int, prefix: str, tree: Tree) -> None:
    with os.scandir(folder) as entries:
        names = sorted(entry.name for entry in entries)
    for name in names:
        path = prefix + name
        try:
            found = os.stat(name, dir_fd=folder, follow_symlinks=False)
            if stat.S_ISDIR(found.st_mode):
                inner = os.open(name, FOLDER, dir_fd=folder)
                try:
                    _walk(inner, path + "/", tree)
                finally:
                    os.close(inner)
            elif stat.S_ISREG(found.st_mode):
                tree.files[path] = found
            else:
                tree.unsafe[path] = "a symlink" if stat.S_ISLNK(found.st_mode) else "a special file"
        except OSError:
            tree.changed.append(path)  # It went away or was replaced during the walk.


@contextmanager
def opened(path: Path, seen: os.stat_result, grows: bool = False) -> Iterator:
    """Give a file open for reading. Raise `Changed` if it is not the file of the walk, or if it
    changes during the read. A file that `grows` can get bytes at its end during the read."""
    try:
        number = os.open(path, READ)
    except OSError as error:
        raise Changed(f"the file cannot be opened: {error.strerror}") from None
    try:
        first = os.fstat(number)
        _same(seen, first, grows)
        with os.fdopen(number, "rb", closefd=False) as file:
            yield file
        _same(first, os.fstat(number), grows)
        _same(first, os.stat(path, follow_symlinks=False), grows)
    finally:
        os.close(number)


def _same(before: os.stat_result, after: os.stat_result, grows: bool) -> None:
    one_file = (before.st_dev, before.st_ino) == (after.st_dev, after.st_ino)
    if grows:
        unchanged = after.st_size >= before.st_size
    else:
        unchanged = (before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns)
    if not (one_file and stat.S_ISREG(after.st_mode) and unchanged):
        raise Changed("the file changed or was replaced during the check")


def digest(
    path: Path, seen: os.stat_result, limit: int | None = None, algorithm: str = "sha256"
) -> bytes:
    """Return the digest of a file, or of its first `limit` bytes for a log that grows."""
    want = seen.st_size if limit is None else limit
    hasher = hashlib.new(algorithm)
    with opened(path, seen, grows=limit is not None) as file:
        while want > 0:
            chunk = file.read(min(1 << 20, want))  # One MB for each read.
            if not chunk:
                raise Changed("the file is shorter than at the start of the check")
            hasher.update(chunk)
            want -= len(chunk)
    return hasher.digest()
