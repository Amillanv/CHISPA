"""The expected coverage of a comparison: the files and the scans that a frozen scope expects.

A person writes the expected files of each unit before the run, from the calendar, the grid and
the catalogue of the provider, not from the files of a copy. The comparison then reports each
expected file that is absent in `data/raw`, in the copy or in the two, each mask file with fewer
scans than expected, and each mask file whose scans it cannot read. It reads files only.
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


def coverage(check: Check, side) -> tuple[list[Finding], dict]:
    """Return the findings and the numbers of the expected files and scans of the scope."""
    findings, absent, scans, total = [], Counter(), Counter(), 0
    for item in side.scope.get("expected", []):
        for name in item["files"]:
            total += 1
            here = (name in check.tree.files, name in side.tree.files)
            if here in PLACES:
                absent[PLACES[here]] += 1
                text = f"an expected file of {item['unit']} is absent in {PLACES[here]}"
                findings.append(Finding("copy", name, REVIEW, text))
            if item.get("scans_per_file"):
                findings += _scan_findings(check, side, name, item["scans_per_file"], scans)
    numbers = {"expected_files": total, "absent": dict(absent), "fewer_scans": scans["fewer"]}
    return findings, numbers | {"scans_not_read": scans["not read"]}


def _scan_findings(check: Check, side, name: str, want: int, counts: Counter) -> list[Finding]:
    """Return a finding for each side with fewer distinct scans than expected, and for each side
    where the scans cannot be read: then the expected scans are not verified."""
    found = []
    for place, root, tree in (
        ("data/raw", check.root, check.tree),
        ("the copy", side.root, side.tree),
    ):
        if name not in tree.files:
            continue
        got = _scans(root, tree, name)
        if got is None:
            counts["not read"] += 1
            text = f"the scans cannot be read in {place}: the expected scans are not verified"
            found.append(Finding("copy", name, REVIEW, text))
        elif got < want:
            counts["fewer"] += 1
            text = f"{got} of {want} expected scans in {place}"  # Distinct scan times.
            found.append(Finding("copy", name, REVIEW, text))
    return found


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
