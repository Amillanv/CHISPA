"""A candidate manifest of schema 2: the anchored state of the raw folder after a clean check.

The candidate keeps the fingerprint of its parent, the role of each file, the rows of each log and
the scans of each growing mask file. Content that the parent did not anchor gets `since:
candidate`: the candidate does not say that it was correct before. A known historical difference
goes to `unresolved`, not to `approved_changes`. A person reviews and installs a candidate: this
module writes no file and approves nothing.
"""

import hashlib
import io

from chispa.sources import raw_check, raw_files, raw_schema2
from chispa.sources import raw_manifest as files
from chispa.sources.raw_manifest import FAIL, Check, ManifestError

OUTSIDE = {"temporary": "a temporary file", "ignored": "no data", None: "no family"}


def build(root, parent_path, approved: str, evidence: dict, made: dict) -> dict:
    """Return a candidate manifest for the raw folder `root` with the parent at `parent_path`.

    `evidence` has `unresolved` (records of known differences) and `provenance` (a text for each
    path). `made` has `created_at`, `repository` and `commit`. Raise `ManifestError` if the check
    of the parent cannot run or has a failure: a candidate must not anchor a failure.
    """
    found = raw_check.checked(root, parent_path, approved)
    if isinstance(found, str):
        raise ManifestError(found)
    check, findings, _, _ = found
    failed = [finding for finding in findings if finding.level == FAIL]
    if failed:
        first = failed[0]
        raise ManifestError(f"The check has {len(failed)} failures: {first.path}: {first.text}")
    entries, outside = [], []
    for name in sorted(check.tree.files):
        family, _ = raw_files.family_of(name)
        role = raw_schema2.role_of(family) if family else None
        if role is None:
            why = OUTSIDE.get(family.role if family else None, "no role in schema 2")
            outside.append(f"{name}: {why}")
            continue
        entries.append(_entry(check, name, role, evidence.get("provenance", {}).get(name)))
    # Each unresolved difference of the parent stays: no record resolves it.
    unresolved = list(check.manifest.unresolved)
    unresolved += [item for item in evidence.get("unresolved", []) if item not in unresolved]
    body = made | {"schema_version": 2, "algorithm": "sha256", "dataset_path": str(root)}
    body |= {
        "parent_sha256": check.manifest.sha256,
        "approved_changes": [],
        "unresolved": unresolved,
    }
    body |= {"files": entries, "file_count": len(entries)}
    return body | {"total_bytes": sum(entry["bytes"] for entry in entries), "not_anchored": outside}


def _entry(check: Check, name: str, role: str, provenance: str | None) -> dict:
    """Return the schema 2 entry of one file. Since: parent only for what the parent anchored."""
    seen, parent = check.tree.files[name], check.manifest.files.get(name)
    grows = role in ("append-only", "operational")
    if grows:  # A log can grow during the read: its digests are of the bytes of the walk.
        with files.opened(check.root / name, seen, grows=True) as file:
            data = file.read(seen.st_size)
        sha256, rows = hashlib.sha256(data).hexdigest(), raw_schema2.row_digests(io.BytesIO(data))
    else:
        sha256 = files.digest(check.root / name, seen).hex()
    entry = {"path": name, "bytes": seen.st_size, "sha256": sha256, "role": role}
    entry["since"] = "parent" if parent and role != "growing" and role != "mutable" else "candidate"
    if grows:
        entry |= {
            "rows": len(rows),
            "row_sha256": rows,
            "parent_bytes": parent["bytes"] if parent else None,
        }
    if role == "growing":
        with files.opened(check.root / name, seen) as file:
            arrays, scans = raw_schema2.scan_records(file)
        old = parent.get("scans") if parent else None
        same = parent is not None and parent["sha256"] == sha256
        # A parent of schema 1 has no scans: a changed file is not proven, thus it starts here.
        entry["since"] = "parent" if same or old is not None else "candidate"
        entry |= {"arrays": arrays, "scans": scans, "parent_scans": len(old) if old else None}
    return entry | ({"provenance": provenance} if provenance else {})
