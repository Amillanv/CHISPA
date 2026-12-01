"""The integrity rules of the check of the raw files: each file against the trusted manifest.

A file of the manifest is anchored: it must keep its fingerprint, and a log must keep its
anchored start. A bucket object must have the MD5 of its local file. A file that is not in the
manifest is unanchored: the check gives its family and its structure problems, and it does not
say that the file is correct. Each entry of the manifest gets one status in the report.
"""

import base64
import hashlib
import json
from collections import Counter
from datetime import UTC, date, timedelta

from chispa import config
from chispa.sources import bucket, raw_files, weather
from chispa.sources.raw_files import (
    CHECK_ERRORS,
    GROWING,
    IGNORED,
    LOG,
    MUTABLE,
    RETIRED,
    TEMPORARY,
)
from chispa.sources.raw_manifest import (
    FAIL,
    INFO,
    REVIEW,
    Changed,
    Check,
    Finding,
    digest,
    opened,
    safe_name,
)

# A live log of a day gets rows for some days after that day: FIRMS asks for the day of a pass and
# the 4 days before it, and a pass reads GOES and INPE back `LIVE_LOOKBACK`.
OPEN_DAYS = max(config.LIVE_FIRMS_DAYS - 1, config.LIVE_LOOKBACK.days)
AGAIN = "Do the check again when no pass writes."


def anchored(check: Check) -> tuple[list[Finding], Counter]:
    """Compare each file of the manifest with the raw folder. Count each entry one time."""
    findings: list[Finding] = []
    counts: Counter = Counter()
    for name, entry in sorted(check.manifest.files.items()):
        try:
            status, found = _entry(check, name, entry)
        except Changed as error:
            status, found = "not read", [Finding("integrity", name, REVIEW, f"{error}. {AGAIN}")]
        counts[status] += 1
        findings += found
    if sum(counts.values()) != len(check.manifest.files):
        raise RuntimeError("The check did not count each entry of the manifest one time.")
    return findings, counts


def _entry(check: Check, name: str, entry: dict) -> tuple[str, list[Finding]]:
    family, parts = raw_files.family_of(name)
    role = family.role if family else None
    if role == IGNORED:
        return "ignored", []
    if name not in check.tree.files:
        return _absent(check, name, role)
    if role in (TEMPORARY, MUTABLE):
        return unanchored(check, name)
    unknown = [] if family else [Finding("integrity", name, REVIEW, "no family has this name")]
    if role == LOG:
        status, found = _log(check, name, entry, family, parts)
    elif role == GROWING:
        status, found = _growing(check, name, entry, family, parts)
    else:
        seen = check.tree.files[name]
        same = digest(check.root / name, seen).hex() == entry["sha256"]
        text = f"the SHA-256 is not that of the manifest ({entry['bytes']} bytes then, "
        text += f"{seen.st_size} now)"
        status, found = (
            ("same", []) if same else ("changed", [Finding("integrity", name, FAIL, text)])
        )
    return status, unknown + found


def _absent(check: Check, name: str, role: str | None) -> tuple[str, list[Finding]]:
    if role == TEMPORARY:
        return "temporary, gone", []
    if role == MUTABLE and name.removesuffix(weather.PART) in check.tree.files:
        return "month completed", []
    if role == MUTABLE:
        text = "the part is absent, and its complete month is absent too"
        return "missing", [Finding("integrity", name, REVIEW, text)]
    return "missing", [Finding("integrity", name, FAIL, "the file of the manifest is absent")]


def _log(check: Check, name: str, entry: dict, family, parts: dict) -> tuple[str, list[Finding]]:
    size, seen = entry["bytes"], check.tree.files[name]
    if seen.st_size < size:
        text = f"the log has {seen.st_size} bytes: less than the {size} bytes of the manifest"
        return "cut", [Finding("integrity", name, FAIL, text)]
    if digest(check.root / name, seen, limit=size).hex() != entry["sha256"]:
        text = f"the first {size} bytes are not those of the manifest: an anchored row changed"
        return "rewritten", [Finding("integrity", name, FAIL, text)]
    if seen.st_size == size:
        return "same", []
    text = f"{seen.st_size - size} bytes after the anchored start: unanchored"
    found = [Finding("integrity", name, INFO, text), *_late(check, parts, name, "got new rows")]
    return "start kept", found + structure(check, name, family)


def _growing(
    check: Check, name: str, entry: dict, family, parts: dict
) -> tuple[str, list[Finding]]:
    seen = check.tree.files[name]
    if digest(check.root / name, seen).hex() == entry["sha256"]:
        return "same", []
    found = _late(check, parts, name, "changed") + structure(check, name, family)
    old = entry.get("scans")
    if old is None:
        text = "the file changed. A manifest of schema 1 has no scan digests: the check cannot show"
        text += " that the anchored scans did not change. A same scan count is not proof."
        return "not provable", found + [Finding("integrity", name, REVIEW, text)]
    try:
        with opened(check.root / name, seen) as file:
            now = raw_files.scan_digests(file)
    except CHECK_ERRORS as error:
        text = f"the scans cannot be read: {type(error).__name__}"
        return "not read", found + [Finding("integrity", name, REVIEW, text)]
    if now[: len(old)] != old:
        text = "an anchored scan changed, moved or is absent"
        return "rewritten", found + [Finding("integrity", name, FAIL, text)]
    text = f"{len(now) - len(old)} scans after the anchored scans: unanchored"
    return "start kept", found + [Finding("integrity", name, INFO, text)]


def _late(check: Check, parts: dict, name: str, what: str) -> list[Finding]:
    """Return a finding if a live file of an old day changed after the manifest."""
    closed = check.manifest.created_at.astimezone(UTC).date() - timedelta(days=OPEN_DAYS)
    if "day" not in parts or date.fromisoformat(parts["day"]) >= closed:
        return []
    text = f"the file of {parts['day']} {what} after the manifest, but no pass adds to a day"
    text += f" before {closed}. A stop of the poller or a read-back can explain it."
    text += " The check found no independent evidence."
    return [Finding("integrity", name, REVIEW, text)]


def structure(check: Check, name: str, family) -> list[Finding]:
    """Return the structure problems of one file of the raw folder."""
    if family is None or not family.content:
        return []
    try:
        with opened(check.root / name, check.tree.files[name], grows=family.role == LOG) as file:
            problems = raw_files.structure(family, file)
    except Changed as error:
        return [Finding("structure", name, REVIEW, f"{error}. {AGAIN}")]
    return [Finding("structure", name, FAIL, problem) for problem in problems]


def unanchored(check: Check, name: str) -> tuple[str, list[Finding]]:
    """Return the status and the findings of a file that the manifest does not anchor."""
    family, parts = raw_files.family_of(name)
    if family is None:
        return "unknown", [
            Finding("integrity", name, REVIEW, "unknown file: no family has this name")
        ]
    if family.role == IGNORED:
        return "ignored", []
    if family.role == TEMPORARY:
        text = "a temporary file: a write in progress, or a write that stopped"
        return "temporary", [Finding("integrity", name, REVIEW, text)]
    if family.role == MUTABLE:
        return "operational", _part(check, name) + structure(check, name, family)
    if family.role == RETIRED:
        text = "a new file in a family that no code writes now"
        return "new, retired family", [Finding("integrity", name, REVIEW, text)]
    found = [Finding("integrity", name, INFO, "new file with no approved fingerprint: unanchored")]
    return "unanchored", found + _late(check, parts, name, "is new") + structure(
        check, name, family
    )


def _part(check: Check, name: str) -> list[Finding]:
    """Return the findings of a weather file of the month in progress."""
    complete = name.removesuffix(weather.PART)
    folder, month = complete.rsplit("/", 1)
    kind, rest = name.split("/", 1)
    other = f"{'wind' if kind == 'weather' else 'weather'}/{rest}"
    months = [
        path.rsplit("/", 1)[1] for path in check.tree.files if path.rsplit("/", 1)[0] == folder
    ]
    problems = []
    if complete in check.tree.files:
        problems.append("its complete month exists: the part is old, or a write stopped")
    if any(one.endswith(".npz") and one > month for one in months):
        problems.append("a later month has a complete file: the part is not the month in progress")
    if other not in check.tree.files:
        problems.append(f"the part of the other weather file ({other}) is absent")
    if problems:
        return [Finding("integrity", name, REVIEW, problem) for problem in problems]
    text = "the weather of the month in progress: it changes on purpose, and it has no"
    text += " fingerprint (unanchored)"
    return [Finding("integrity", name, INFO, text)]


def new_files(check: Check) -> tuple[list[Finding], Counter]:
    """Return the findings and the count of the files that are not in the manifest, and the
    findings of the entries that are not safe."""
    findings: list[Finding] = []
    counts: Counter = Counter()
    for name in sorted(set(check.tree.files) - set(check.manifest.files)):
        try:
            status, found = unanchored(check, name)
        except Changed as error:
            status, found = "not read", [Finding("integrity", name, REVIEW, f"{error}. {AGAIN}")]
        counts[status] += 1
        findings += found
    for name, kind in sorted(check.tree.unsafe.items()):
        text = f"the entry is {kind}: the check does not follow it or read it"
        findings.append(Finding("integrity", name, FAIL, text))
    for name in check.tree.changed:
        findings.append(
            Finding("integrity", name, REVIEW, f"the entry changed during the walk. {AGAIN}")
        )
    for name, seen in sorted(check.tree.files.items()):
        if seen.st_nlink > 1:
            text = f"the file has {seen.st_nlink} names (hard links)"
            text += ": a write through a different name changes it"
            findings.append(Finding("integrity", name, REVIEW, text))
    return findings, counts


def bucket_copy(check: Check) -> tuple[list[Finding], dict]:
    """Compare each object of the bucket with its local file. It downloads no object."""
    try:
        objects = bucket.list_objects()
    except (OSError, ValueError) as error:
        text = f"the list of the bucket did not come ({type(error).__name__})"
        text += ": the check of the bucket is not complete"
        return [Finding("bucket", "", REVIEW, text)], {"objects": None}
    findings, counts = [], Counter()
    for name, item in sorted(objects.items()):
        found = _object(check, name, item)
        counts[found.level if found else "same"] += 1
        findings += [found] if found else []
    rows = [
        [name, item.get("generation"), item.get("size"), item.get("md5Hash"), item.get("crc32c")]
        for name, item in sorted(objects.items())
    ]
    inventory = hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()
    return findings, {
        "objects": len(objects),
        "results": dict(sorted(counts.items())),
        "inventory_sha256": inventory,
    }


def _object(check: Check, name: str, item: dict) -> Finding | None:
    """Return a finding for one bucket object, or None if it has the MD5 of its local file."""
    if not safe_name(name):
        return Finding("bucket", repr(name), FAIL, "the object name is not a safe relative path")
    seen, generation = check.tree.files.get(name), item.get("generation", "not given")
    if seen is None:
        if name in check.manifest.files:
            return Finding(
                "bucket", name, FAIL, "the bucket has the file, but the local file is absent"
            )
        return Finding("bucket", name, INFO, "the file is only in the bucket")
    if str(item.get("size")) != str(seen.st_size):
        text = f"the bucket object has {item.get('size')} bytes, the local file {seen.st_size}"
        return Finding("bucket", name, FAIL, text)
    if "md5Hash" not in item:
        text = "the object has no MD5, and the check has no CRC32C code"
        text += ": the check of the object is not complete"
        return Finding("bucket", name, REVIEW, text)
    try:
        local = digest(check.root / name, seen, algorithm="md5")
    except Changed as error:
        return Finding("bucket", name, REVIEW, f"{error}. Do the check again.")
    if base64.b64decode(item["md5Hash"]) != local:
        return Finding(
            "bucket",
            name,
            FAIL,
            f"the MD5 is not that of the bucket object (generation {generation})",
        )
    return None
