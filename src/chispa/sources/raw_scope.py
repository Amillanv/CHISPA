"""The frozen scope of a comparison with a provider copy: the rules, the units, the record of each
acquisition, the expected inventory and the register of evidence.

A person writes the scope before the final comparison and does not change it after a result.
`read_scope` stops if a part is absent or not valid. Thus no outcome comes from a rule, a time or
an explanation that the scope does not hold. This module reads one file only.
"""

import hashlib
import json
import re
from datetime import datetime

from chispa.sources import raw_compare, raw_structures
from chispa.sources import raw_manifest as files
from chispa.sources.raw_files import IGNORED, MUTABLE, TEMPORARY
from chispa.sources.raw_manifest import FAIL, REVIEW

EXACT, LOGICAL, REVISION = "EXACT MATCH", "LOGICAL MATCH", "PROVIDER REVISION"
UNEXPLAINED, INCOMPLETE, NOT_CHECKED = "UNEXPLAINED DIFFERENCE", "INCOMPLETE", "NOT CHECKED"
EXPLAINED = "EXPLAINED LOCAL DIFFERENCE"
OUTCOMES = (EXACT, LOGICAL, REVISION, EXPLAINED, UNEXPLAINED, INCOMPLETE, NOT_CHECKED)
# The outcomes that are not a pass. A person reviews an explained local difference.
LEVELS = {REVISION: REVIEW, EXPLAINED: REVIEW, UNEXPLAINED: FAIL, INCOMPLETE: REVIEW}
NOT_COMPARED = {MUTABLE: "it changes on purpose", TEMPORARY: "a temporary file", IGNORED: "no data"}
REVISION_RULE = "a new product version on each side, and a provider entry for the exact difference"
EXPLAINED_RULE = "a local entry for the path and the exact difference; a new one stays unexplained"
OPEN_DAY = "a log or a growing file of a day that was not over at the start of its acquisition"
# A register entry: each text must say something, and the difference is one exact SHA-256.
EXPLAINED_KEYS = {"path", "difference_sha256", "kind", "cause", "evidence", "impact"}
TEXTS = ("path", "cause", "evidence", "impact")
SHA256 = re.compile(r"[0-9a-f]{64}")
# The name of an inventory unit: the source, the year or "all", and a label if necessary.
UNIT = re.compile(r"(?P<source>[a-z0-9_]+)/(?P<year>[0-9]{4}|all)(?: .+)?")


def protocol() -> dict:
    """Return the rules of the comparison. The scope of a run must hold the same rules, frozen
    before the run: then a report says which rules made it."""
    return {
        "keys": [list(key) for key in raw_compare.KEYS],
        "not_compared": {
            "fields": sorted(raw_structures.VOLATILE),
            "answer_times": ["/".join(path) for path in raw_structures.ANSWER_TIMES],
            "roles": NOT_COMPARED,
            "open_day": OPEN_DAY,
        },
        "levels": {outcome: LEVELS.get(outcome, "pass") for outcome in OUTCOMES},
        "provider_revision": REVISION_RULE,
        "explained": EXPLAINED_RULE,
    }


def read_scope(path) -> dict:
    """Read the frozen scope of a run. Raise `ManifestError` if a part is absent, not valid, or not
    frozen. The fingerprint is of the bytes that this function parses: one read."""
    try:
        data = files.read_bytes(path)
        body = json.loads(data)
    except (OSError, ValueError) as error:
        raise files.ManifestError(f"The scope {path} cannot be read: {error}") from error
    if not _units_valid(body) or "seed" not in body or "made_at" not in body:
        raise files.ManifestError(f"The scope {path} must have made_at, seed and units.")
    if body.get("protocol") != protocol():
        raise files.ManifestError(
            f"The scope {path} has no frozen protocol, or not the rules of this code."
        )
    if not all(_registered(entry) for entry in body.get("explained", [])):
        raise files.ManifestError(
            f"The register of evidence of {path} is not valid: each entry needs {sorted(TEXTS)}"
            " as texts, a kind, and the SHA-256 of one exact difference."
        )
    for problem, units in (
        ("no explicit expected inventory", absent_units(body["units"], body.get("expected"))),
        ("no record of its acquisition", unacquired(body["units"], body.get("acquisitions"))),
    ):
        if units:
            raise files.ManifestError(f"In the scope {path}, {units} has {problem}.")
    return body | {"sha256": hashlib.sha256(data).hexdigest()}


def _units_valid(body: object) -> bool:
    units = body.get("units") if isinstance(body, dict) else None
    return isinstance(units, list) and all(
        isinstance(unit, dict)
        and isinstance(unit.get("source"), str)
        and (unit.get("years") is None or all(type(y) is int for y in unit["years"]))
        for unit in units
    )


def _registered(entry: object) -> bool:
    """Return True for a complete register entry."""
    return (
        isinstance(entry, dict)
        and set(entry) == EXPLAINED_KEYS
        and entry["kind"] in ("local", "provider")
        and isinstance(entry["difference_sha256"], str)
        and SHA256.fullmatch(entry["difference_sha256"]) is not None
        and all(isinstance(entry[key], str) and entry[key].strip() for key in TEXTS)
    )


def _wanted(units: list[dict]) -> list[tuple[str, int | None]]:
    """Return the source and the year of each selected unit. None: a unit with no years."""
    return [(unit["source"], year) for unit in units for year in (unit.get("years") or [None])]


def absent_units(units: list[dict], expected: object) -> list[str]:
    """Return each selected unit with no explicit expected inventory: the source and the year of
    an inventory must be those of the unit. A bad inventory gives each unit."""
    valid = isinstance(expected, list) and all(
        isinstance(item, dict)
        and isinstance(item.get("unit"), str)
        and UNIT.fullmatch(item["unit"])
        and isinstance(item.get("files"), list)
        and all(isinstance(name, str) for name in item["files"])
        and (item.get("scans_per_file") is None or type(item["scans_per_file"]) is int)
        for item in expected
    )
    if not valid:
        return [unit["source"] for unit in units]
    have = [UNIT.fullmatch(item["unit"]) for item in expected]
    return [
        f"{source}/{year or 'all'}"
        for source, year in _wanted(units)
        if not any(m["source"] == source and (year is None or _year(m) == year) for m in have)
    ]


def _year(match: re.Match) -> int:
    return 0 if match["year"] == "all" else int(match["year"])


def unacquired(units: list[dict], records: object) -> list[str]:
    """Return each selected unit with no record of its acquisition. A record has the source, the
    year (None for each year) and the start time with its zone, from the acquisition itself."""
    valid = isinstance(records, list) and all(
        isinstance(record, dict)
        and isinstance(record.get("source"), str)
        and (record.get("year") is None or type(record["year"]) is int)
        and _time(record.get("started_at")) is not None
        for record in records
    )
    if not valid:
        return [unit["source"] for unit in units]
    return [
        f"{source}/{year or 'all'}"
        for source, year in _wanted(units)
        if not any(r["source"] == source and r.get("year") in (None, year) for r in records)
    ]


def _time(text: object) -> datetime | None:
    try:
        time = datetime.fromisoformat(text) if isinstance(text, str) else None
    except ValueError:
        return None
    return time if time is not None and time.utcoffset() is not None else None


def started(scope: dict, source: str, year: int | None) -> datetime:
    """Return the earliest recorded start of an acquisition of one source and year. An earlier
    start keeps more days open, thus fewer files are compared, not more."""
    return min(
        _time(record["started_at"])
        for record in scope["acquisitions"]
        if record["source"] == source and (year is None or record.get("year") in (None, year))
    )
