"""The file entries of a manifest of schema 2: their form, how to make them, how to compare them.

Schema 2 keeps the role of each file. An append-only file keeps a digest of each anchored row,
and a growing mask file keeps each anchored scan: its times, the digest of its mask, and the
names, types and shapes of its arrays. A change of anchored content then gets a kind: missing,
modified, reordered or duplicated. `since` says which manifest first anchored the content: a
manifest never claims the integrity of content from before it. This module reads files only.
"""

import csv
import hashlib
import io
from collections import Counter

import numpy as np

from chispa.sources import raw_files

ROLES = ("immutable", "append-only", "growing", "mutable", "operational")
# The role of each role of the family table. Our own records of the operation are operational.
ROLE_OF = {
    raw_files.FIXED: "immutable",
    raw_files.RETIRED: "immutable",
    raw_files.LOG: "append-only",
}
ROLE_OF |= {raw_files.GROWING: "growing", raw_files.MUTABLE: "mutable"}
OPERATIONAL = ("live_polls", "live_texts")  # The poll log and the text log: not provider data.
KEYS = {
    "immutable": set(),
    "append-only": {"rows", "row_sha256", "parent_bytes"},
    "operational": {"rows", "row_sha256", "parent_bytes"},
    "growing": {"arrays", "scans", "parent_scans"},
    "mutable": set(),
}
COMMON = {"path", "bytes", "sha256", "role", "since", "provenance"}
SCAN_KEYS = {"time", "seen", "published", "mask_sha256"}
UNRESOLVED_KEYS = {"path", "kind", "detail", "cause", "evidence", "impact"}
CHANGE_KEYS = {"path", "old_sha256", "new_sha256", "reason", "evidence"}


def role_of(family: raw_files.Family) -> str | None:
    """Return the schema 2 role of a family, or None for a file that a manifest does not keep."""
    if family.name in OPERATIONAL:
        return "operational"
    return ROLE_OF.get(family.role)


def problems(entry: dict) -> list[str]:
    """Return what is wrong in the form of one schema 2 file entry. An empty list: no problem."""
    role = entry.get("role")
    if role not in ROLES:
        return [f"the role {role!r} is not one of {ROLES}"]
    found = (
        []
        if entry.get("since") in ("parent", "candidate")
        else ["since is not parent or candidate"]
    )
    if not set(entry) <= COMMON | KEYS[role]:
        found.append(
            f"unknown keys for the role {role}: {sorted(set(entry) - COMMON - KEYS[role])}"
        )
    if role in ("append-only", "operational"):
        digests = entry.get("row_sha256")
        good = isinstance(digests, list) and all(_hex(one) for one in digests)
        if not good or entry.get("rows") != len(digests):
            found.append("the row digests are not a list of SHA-256 values with one for each row")
    if role == "growing":
        scans = entry.get("scans")
        good = isinstance(scans, list) and all(
            isinstance(s, dict) and set(s) == SCAN_KEYS for s in scans
        )
        if not good or not all(_hex(scan["mask_sha256"]) for scan in scans):
            found.append(
                "the scans are not a list of records with time, seen, published, mask_sha256"
            )
        if not isinstance(entry.get("arrays"), dict):
            found.append("the arrays are not a record of names, types and shapes")
    return found


def top_problems(body: dict, files: dict[str, dict]) -> list[str]:
    """Return what is wrong in the parent, the approved changes and the unresolved differences of a
    manifest of schema 2. An approved change must agree with the file entry of its path."""
    found = [] if _hex(body.get("parent_sha256")) else ["no parent_sha256"]
    changes, unresolved = body.get("approved_changes"), body.get("unresolved", [])
    if not isinstance(changes, list) or not all(
        isinstance(c, dict) and set(c) == CHANGE_KEYS for c in changes
    ):
        return [*found, "approved_changes is not a list of complete changes"]
    for change in changes:
        entry = files.get(change["path"])
        if change["new_sha256"] != (entry["sha256"] if entry else None):
            found.append(f"the approved change of {change['path']} disagrees with its file entry")
        if not all(
            isinstance(change[k], str) and change[k].strip() for k in ("reason", "evidence")
        ):
            found.append(f"the approved change of {change['path']} has no reason or no evidence")
        if not all(change[k] is None or _hex(change[k]) for k in ("old_sha256", "new_sha256")):
            found.append(f"the approved change of {change['path']} has a SHA-256 that is not valid")
    if not isinstance(unresolved, list) or not all(
        isinstance(u, dict) and set(u) == UNRESOLVED_KEYS for u in unresolved
    ):
        found.append("unresolved is not a list of complete records")
    outside = body.get("not_anchored", [])
    if not isinstance(outside, list) or not all(isinstance(item, str) for item in outside):
        found.append("not_anchored is not a list of texts")
    return found


def _hex(value: object) -> bool:
    return (
        isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)
    )


def row_digests(file: io.BufferedIOBase) -> list[str]:
    """Return the SHA-256 of each row after the header of a CSV log, in the sequence of the file."""
    text = io.TextIOWrapper(file, encoding="utf-8", errors="surrogateescape", newline="")
    try:
        reader = csv.reader(text)
        next(reader, None)
        return [_digest("\x1f".join(row).encode("utf-8", "surrogateescape")) for row in reader]
    finally:
        text.detach()


def scan_records(file: io.BufferedIOBase) -> tuple[dict, list[dict]]:
    """Return the names, types and shapes of the arrays of a mask file, and a record of each scan.

    A record has the times of the scan and the SHA-256 of its mask."""
    with np.load(file, allow_pickle=False) as data:
        arrays = {name: data[name] for name in data.files}
    meta = {
        name: {"dtype": array.dtype.str, "shape": list(array.shape)}
        for name, array in arrays.items()
    }
    scans = []
    for n, time in enumerate(arrays["times"]):
        record = {"time": str(time), "mask_sha256": _digest(arrays["mask"][n].tobytes())}
        for name in ("seen", "published"):
            record[name] = str(arrays[name][n]) if name in arrays else None
        scans.append(record)
    return dict(sorted(meta.items())), scans


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def row_changes(anchored: list[str], now: list[str]) -> dict:
    """Return how the anchored rows of a log changed. An empty record: they are the first rows."""
    if now[: len(anchored)] == anchored:
        again = sum(1 for row in now[len(anchored) :] if row in set(anchored))
        return {"duplicated_after": again} if again else {}
    before, after = Counter(anchored), Counter(now)
    found = {
        "missing_or_modified": sum((before - after).values()),
        "duplicated": sum(max(0, after[row] - before[row]) for row in before),
    }
    found["reordered"] = _reordered(anchored, now)
    last = max((n for n, row in enumerate(now) if row in before), default=-1)
    found["inserted"] = sum(1 for row in now[: last + 1] if row not in before)
    return {key: value for key, value in found.items() if value}


def scan_changes(anchored: list[dict], now: list[dict]) -> dict:
    """Return how the anchored scans of a mask file changed: missing, modified, reordered or
    duplicated. An empty record: each anchored scan is the same and at the same place. A scan that
    was two times in the anchored file must be two times again, in the same sequence."""
    if now[: len(anchored)] == anchored:
        again = sorted({s["time"] for s in now[len(anchored) :]} & {s["time"] for s in anchored})
        return {"duplicated_after": again} if again else {}
    before, after = _by_time(anchored), _by_time(now)
    found = {
        "missing": [time for time in before if time not in after],
        "modified": [t for t, old in before.items() if t in after and after[t][: len(old)] != old],
        "duplicated": [t for t, old in before.items() if len(after.get(t, [])) > len(old)],
        "reordered": _reordered([s["time"] for s in anchored], [s["time"] for s in now]),
    }
    # A new scan before or among the anchored scans: the anchored scans are not the first scans.
    last = max((n for n, scan in enumerate(now) if scan["time"] in before), default=-1)
    found["inserted"] = [s["time"] for s in now[: last + 1] if s["time"] not in before]
    return {key: value for key, value in found.items() if value}


def _by_time(scans: list[dict]) -> dict[str, list[dict]]:
    """Return the records of each scan time, in the sequence of their first place."""
    found: dict[str, list[dict]] = {}
    for scan in scans:
        found.setdefault(scan["time"], []).append(scan)
    return found


def _reordered(anchored: list[str], now: list[str]) -> bool:
    """Return True if the anchored items that stay are in another sequence. An item that was
    anchored two times counts two times: A, B, A to A, A, B is a new sequence."""
    stay = Counter(anchored) & Counter(now)

    def kept(items: list[str]) -> list[str]:
        left, found = Counter(stay), []
        for item in items:
            if left[item] > 0:
                left[item] -= 1
                found.append(item)
        return found

    return kept(anchored) != kept(now)
