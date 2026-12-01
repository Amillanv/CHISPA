"""The comparison of the public bucket with the raw folder: the area bucket of `chispa verify`.

Each object of the bucket must have the size and the MD5 of its local file. The comparison lists
the bucket and downloads no object. It writes no file.
"""

import base64
import hashlib
import json
from collections import Counter

from chispa.sources import bucket
from chispa.sources.raw_manifest import (
    FAIL,
    INFO,
    REVIEW,
    Changed,
    Check,
    Finding,
    digest,
    safe_name,
)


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
