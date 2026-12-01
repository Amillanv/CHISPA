"""The expected coverage of a comparison: the files and the scans that a frozen scope expects.

A person writes the expected files of each unit before the run, from the calendar, the grid and
the catalogue of the provider, not from the files of a copy. The comparison then reports each
expected file that is absent in `data/raw`, in the copy or in the two, and each mask file with
fewer scans than expected. It reads files only.
"""

from collections import Counter

import numpy as np

from chispa.sources import raw_manifest as files
from chispa.sources.raw_files import CHECK_ERRORS
from chispa.sources.raw_manifest import REVIEW, Check, Finding

PLACES = {
    (False, True): "data/raw",
    (True, False): "the copy",
    (False, False): "data/raw and the copy",
}


def valid(expected: object) -> bool:
    """Return True for a list of units, each with its expected files and its scans for each file."""
    return isinstance(expected, list) and all(
        isinstance(item, dict)
        and isinstance(item.get("unit"), str)
        and isinstance(item.get("files"), list)
        and all(isinstance(name, str) for name in item["files"])
        and (item.get("scans_per_file") is None or type(item["scans_per_file"]) is int)
        for item in expected
    )


def absent_units(units: list[dict], expected: object) -> list[str]:
    """Return each selected unit with no explicit expected inventory. An absent or a bad inventory
    gives each unit: a file in neither folder must not pass with no finding."""
    if not valid(expected):
        return [unit["source"] for unit in units]
    names = [item["unit"] for item in expected]
    wanted = [
        f"{unit['source']}/{year}" if year is not None else f"{unit['source']}/"
        for unit in units
        for year in (unit.get("years") or [None])
    ]
    return [want for want in wanted if not any(name.startswith(want) for name in names)]


def coverage(check: Check, side) -> tuple[list[Finding], dict]:
    """Return the findings and the numbers of the expected files and scans of the scope."""
    findings, absent, fewer, total = [], Counter(), 0, 0
    for item in side.scope.get("expected", []):
        for name in item["files"]:
            total += 1
            here = (name in check.tree.files, name in side.tree.files)
            if here in PLACES:
                absent[PLACES[here]] += 1
                text = f"an expected file of {item['unit']} is absent in {PLACES[here]}"
                findings.append(Finding("copy", name, REVIEW, text))
            want = item.get("scans_per_file")
            for place, root, tree in (
                ("data/raw", check.root, check.tree),
                ("the copy", side.root, side.tree),
            ):
                got = _scans(root, tree, name) if want and name in tree.files else None
                if got is not None and got < want:
                    fewer += 1
                    text = f"{got} of {want} expected scans in {place}"  # Distinct scan times.
                    findings.append(Finding("copy", name, REVIEW, text))
    return findings, {"expected_files": total, "absent": dict(absent), "fewer_scans": fewer}


def _scans(root, tree, name: str) -> int | None:
    """Return the number of distinct scan times of a mask file, or None if it cannot be read.
    A repeated time is not a second scan."""
    try:
        with (
            files.opened(root / name, tree.files[name]) as file,
            np.load(file, allow_pickle=False) as data,
        ):
            return len({str(time) for time in data["times"]})
    except (files.Changed, *CHECK_ERRORS):
        return None
