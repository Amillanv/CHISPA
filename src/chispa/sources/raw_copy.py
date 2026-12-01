"""The comparison of a second copy of the raw files with `data/raw`: `chispa verify --copy`.

A person gets the second copy from the providers with the existing commands, in a separate
working folder, and writes the scope of the comparison before it. Each file of the scope gets
one outcome. A second acquisition through the same code shows that the acquisition repeats.
It does not show that the code reads the provider data correctly. This module reads files only.
"""

import hashlib
import json
import os
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from chispa.sources import raw_compare, raw_coverage, raw_files, raw_scope
from chispa.sources import raw_manifest as files
from chispa.sources.raw_files import CHECK_ERRORS, GROWING, LOG
from chispa.sources.raw_manifest import Check, Finding
from chispa.sources.raw_scope import (
    EXACT,
    EXPLAINED,
    INCOMPLETE,
    LEVELS,
    LOGICAL,
    NOT_CHECKED,
    NOT_COMPARED,
    OUTCOMES,
    REVISION,
    UNEXPLAINED,
)

# The families that one command writes, where they are not the folder of the command.
COMMANDS = {
    "poll": ("live_goes", "live_goes_mask", "live_mask", "live_mask_grid", "live_inpe_file"),
    "weather": ("weather", "wind", "weather_part", "wind_part"),
}
COMMAND_OF = {family: command for command, names in COMMANDS.items() for family in names}
LIMIT = "a second acquisition through the same code does not test that the code reads correctly"


@dataclass(frozen=True)
class Side:
    """The copy: its raw folder, its files, and its frozen scope with the register of evidence."""

    root: Path
    tree: files.Tree
    scope: dict

    def known(self, name: str, difference: str) -> dict | None:
        """Return the register entry of one exact difference of one file, or None."""
        found = [
            e
            for e in self.scope.get("explained", [])
            if (e["path"], e["difference_sha256"]) == (name, difference)
        ]
        return found[0] if found else None


def selected(name: str, scope: dict) -> tuple[str, int | None] | None:
    """Return the command and the year of a path if the scope selects it, or None."""
    family, parts = raw_files.family_of(name)
    command = COMMAND_OF.get(family.name if family else "", name.split("/", 1)[0])
    text = parts.get("year") or parts.get("day", "")[:4]
    year = int(text) if text else None
    for unit in scope["units"]:
        if unit["source"] == command and (
            year is None or unit.get("years") is None or year in unit["years"]
        ):
            return command, year
    return None


def unit_of(name: str, scope: dict) -> str | None:
    """Return the unit of the scope that a path is in, as `command/year`, or None."""
    found = selected(name, scope)
    return None if found is None else f"{found[0]}/{found[1] or 'all'}"


def compare(check: Check, copy_root: Path, scope: dict) -> tuple[list[Finding], dict]:
    """Compare each file of the scope in `data/raw` with its file in the copy, and the expected
    files and scans of the scope with the two folders."""
    ours, theirs = Path(os.path.realpath(check.root)), Path(os.path.realpath(copy_root))
    if ours == theirs or ours in theirs.parents or theirs in ours.parents:
        raise files.ManifestError(
            f"{copy_root} is not a second copy: it is the raw folder, or in it."
        )
    side = Side(copy_root, files.walk(copy_root), scope)
    names = (set(check.tree.files) | set(side.tree.files)) - set(side.tree.unsafe)
    rows = [_row(check, side, name) for name in sorted(names)]
    rows += [
        {
            "path": name,
            "unit": unit_of(name, scope),
            "outcome": INCOMPLETE,
            "why": f"the copy has {kind}",
        }
        for name, kind in sorted(side.tree.unsafe.items())
    ]
    findings = [
        Finding("copy", row["path"], LEVELS[row["outcome"]], f"{row['outcome']}: {row['why']}")
        for row in rows
        if row["outcome"] in LEVELS
    ]
    gaps, coverage = raw_coverage.coverage(check, side)
    return findings + gaps, summary(scope, rows, copy_root) | {"coverage": coverage}


def _row(check: Check, side: Side, name: str) -> dict:
    """Return the outcome of one path that is in `data/raw`, in the copy, or in the two."""
    family, parts = raw_files.family_of(name)
    unit = unit_of(name, side.scope)
    row = {"path": name, "unit": unit}
    if unit is None:
        return row | {"outcome": NOT_CHECKED, "why": "outside the scope"}
    if family is None or family.role in NOT_COMPARED:
        why = NOT_COMPARED.get(family.role, "no family") if family else "no family"
        return row | {"outcome": NOT_CHECKED, "why": why}
    if name not in check.tree.files:
        return row | {"outcome": NOT_CHECKED, "why": "only in the copy"} | _copy(side, name)
    row["ours"] = _fingerprint(check.root, check.tree, name)
    if name not in side.tree.files:
        return row | {"outcome": INCOMPLETE, "why": "the copy has no file"}
    row |= _copy(side, name)
    # The recorded start of the acquisition, not a file time: a copy can change its file times.
    begun = raw_scope.started(side.scope, *selected(name, side.scope))
    if family.role in (LOG, GROWING) and parts.get("day", "") >= begun.date().isoformat():
        return row | {
            "outcome": NOT_CHECKED,
            "why": "the day was open at the start of the acquisition",
        }
    if row["ours"]["sha256"] == row["copy"]["sha256"]:
        return row | {
            "outcome": EXACT,
            "why": "the same bytes",
            "records": _count(check, name, family),
        }
    return row | _content(check, side, name, family)


def _count(check: Check, name: str, family) -> int | None:
    """Return the rows or the values of a file with the same bytes as its copy."""
    try:
        with files.opened(check.root / name, check.tree.files[name]) as file:
            return raw_compare.records(family.content, file)
    except (files.Changed, *CHECK_ERRORS):
        return None


def _fingerprint(root: Path, tree: files.Tree, name: str) -> dict:
    seen = tree.files[name]
    return {"bytes": seen.st_size, "sha256": files.digest(root / name, seen).hex()}


def _copy(side: Side, name: str) -> dict:
    return {"copy": _fingerprint(side.root, side.tree, name)}


def _content(check: Check, side: Side, name: str, family) -> dict:
    """Return the outcome of two files with other bytes, from their content and the register."""
    try:
        with files.opened(check.root / name, check.tree.files[name]) as ours:
            with files.opened(side.root / name, side.tree.files[name]) as other:
                found = raw_compare.content(family.content, ours, other)
    except (files.Changed, *CHECK_ERRORS) as error:
        return {"outcome": INCOMPLETE, "why": f"the content cannot be compared: {error}"}
    if found["same"]:
        return {"outcome": LOGICAL, "why": "the same content, other bytes", "content": found}
    difference = hashlib.sha256(json.dumps(found, sort_keys=True, default=str).encode()).hexdigest()
    known, base = side.known(name, difference), {"content": found, "difference_sha256": difference}
    versions = found.get("versions") or {"ours": [], "copy": []}
    new = bool(
        versions["ours"] and versions["copy"] and not set(versions["ours"]) & set(versions["copy"])
    )
    if known and known["kind"] == "provider" and new:
        why = f"the product version changed: {versions['ours']} to {versions['copy']}"
        return base | {"outcome": REVISION, "why": why, "explanation": known}
    if known and known["kind"] == "local":
        return base | {"outcome": EXPLAINED, "why": known["cause"], "explanation": known}
    why = "the content differs" + (
        "; a version change with no provenance in the register" if new else ""
    )
    return base | {"outcome": UNEXPLAINED, "why": why}


def summary(scope: dict, rows: list[dict], copy_root: Path) -> dict:
    """Return the outcomes by unit, the rows of the files that were compared, and the scope."""
    units: dict[str, Counter] = {}
    for row in rows:
        units.setdefault(row.get("unit") or "outside the scope", Counter())[row["outcome"]] += 1
    shown = [row for row in rows if row["why"] != "outside the scope"]  # The others: a count.
    return {
        "path": str(copy_root),
        "scope": {key: scope[key] for key in ("made_at", "seed", "units", "sha256")},
        "outcomes": dict(Counter(row["outcome"] for row in rows)),
        "units": {unit: dict(sorted(counts.items())) for unit, counts in sorted(units.items())},
        "records_compared": _records(rows),
        "files": shown,
        "limit": LIMIT,
    }


def _records(rows: list[dict]) -> dict[str, int]:
    """Return, for each unit, the number of rows or values that a content comparison read."""
    found: Counter = Counter()
    for row in rows:
        records = row.get("records") or row.get("content", {}).get("records")
        if records:
            found[row["unit"]] += records
    return dict(sorted(found.items()))


def to_text(found: dict) -> list[str]:
    """Return the lines of the comparison with the copy for a person: the numbers by unit, each
    difference, and the files that the comparison could not finish, by reason."""
    scope = found["scope"]
    lines = [f"\nCopy: {found['path']}", f"Scope: made {scope['made_at']}, seed {scope['seed']}"]
    lines += [f"Scope SHA-256: {scope['sha256']}"]
    lines += [
        "Outcomes: " + ", ".join(f"{key} {found['outcomes'].get(key, 0)}" for key in OUTCOMES)
    ]
    for unit, counts in found["units"].items():
        lines.append(f"  {unit:24} " + ", ".join(f"{key} {value}" for key, value in counts.items()))
    for row in found["files"]:
        if row["outcome"] in (REVISION, EXPLAINED, UNEXPLAINED):
            lines.append(f"  {row['outcome']}: {row['path']}: {row['why']}")
    reasons = Counter(row["why"] for row in found["files"] if row["outcome"] == INCOMPLETE)
    lines += [f"  INCOMPLETE ({count} files): {why}" for why, count in sorted(reasons.items())]
    coverage = found.get("coverage") or {}
    lines.append(
        f"Expected files: {coverage.get('expected_files', 0)}, absent: {coverage.get('absent', {})}"
    )
    lines.append(f"Files with fewer scans than expected: {coverage.get('fewer_scans', 0)}")
    lines.append(f"Files with scans that cannot be read: {coverage.get('scans_not_read', 0)}")
    return [*lines, f"Limit: {found['limit']}."]
