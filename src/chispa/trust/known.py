"""The known findings of a check: findings that a person examined, with their evidence.

A frozen file lists each known finding with its exact area, path, level and text, and with its
evidence. An approved report of a stage gives the same list: each of its findings to act on. A
finding of a run is known only if it has that exact identity. The report keeps each original
finding and marks each finding to act on as known or unexpected. The exit code does not change:
a known failure is still a failure, and a known review still needs a person. A listed finding
that the check did not find in this run is a review; the module gives no cause for it. It reads
one file only.
"""

import hashlib
import json
from collections.abc import Iterable

from chispa.trust import raw_check
from chispa.trust import raw_manifest as files
from chispa.trust.raw_manifest import FAIL, REVIEW, ManifestError

KEYS = ("area", "path", "level", "text")
ABSENT = "a known finding was not found in this run"


def read_known(path, areas: Iterable[str] | None = None) -> dict:
    """Read the file of known findings. Raise `ManifestError` if it is not valid. `areas` has
    the areas that a finding of the file can name, or None for each area."""
    try:
        data = files.read_bytes(path)
        body = json.loads(data)
    except (OSError, ValueError) as error:
        raise ManifestError(f"The file of known findings {path} cannot be read: {error}") from error
    items = body.get("known") if isinstance(body, dict) else None
    names = None if areas is None else list(areas)
    if not isinstance(items, list) or not all(_valid(item, names) for item in items):
        raise ManifestError(
            f"The file of known findings {path} must have 'known': a list of entries with"
            f" {[*KEYS, 'evidence']}, an area{'' if names is None else f' of {names}'}, the level"
            " review or fail, and a text of evidence."
        )
    identities = [_identity(item) for item in items]
    if len(set(identities)) != len(identities):
        raise ManifestError(f"The file of known findings {path} gives one finding two times.")
    return {"path": str(path), "sha256": hashlib.sha256(data).hexdigest(), "known": items}


def of_report(path) -> dict:
    """Return the known findings that an approved report of a stage gives: each of its findings
    to act on. The evidence of each is the report. Raise `ManifestError` if it has no list of
    findings, or a finding with no area, path, level and text."""
    try:
        data = files.read_bytes(path)
        found = json.loads(data).get("findings")
    except (OSError, ValueError, AttributeError) as error:
        raise ManifestError(f"The approved report {path} cannot be read: {error}") from error
    if not isinstance(found, list):
        raise ManifestError(f"The approved report {path} has no list 'findings'.")
    if not all(isinstance(one, dict) and _named(one) for one in found):
        raise ManifestError(f"The approved report {path} has a finding with no {list(KEYS)}.")
    sha256 = hashlib.sha256(data).hexdigest()
    evidence = f"the approved report {getattr(path, 'name', path)} (SHA-256 {sha256})"
    items = [
        {key: one[key] for key in KEYS} | {"evidence": evidence}
        for one in found
        if one.get("level") in (REVIEW, FAIL)
    ]
    return {"path": str(path), "sha256": sha256, "known": items}


def _named(finding: dict) -> bool:
    return all(isinstance(finding.get(key), str) for key in KEYS)


def _valid(item: object, areas: list[str] | None) -> bool:
    return (
        isinstance(item, dict)
        and set(item) == {*KEYS, "evidence"}
        and all(isinstance(value, str) for value in item.values())
        and item["level"] in (REVIEW, FAIL)
        and (areas is None or item["area"] in areas)
        and all(item[key].strip() for key in ("area", "text", "evidence"))
    )


def _identity(finding: dict) -> tuple[str, ...]:
    return tuple(finding[key] for key in KEYS)


def mark(found: dict, known: dict) -> dict:
    """Return the report with each finding to act on marked by its evidence (known) or None
    (unexpected), and a review for each listed finding that is absent. The code comes from all
    findings: a mark never lowers it. A report with no areas gets none."""
    listed = {_identity(item): item["evidence"] for item in known["known"]}
    present = {_identity(one) for one in found["findings"]}
    absent = [
        {
            "area": item["area"],
            "path": item["path"],
            "level": REVIEW,
            "text": f"{ABSENT}: {item['level']}: {item['text']} Evidence: {item['evidence']}",
        }
        for item in known["known"]
        if _identity(item) not in present
    ]
    findings = sorted((dict(one) for one in found["findings"] + absent), key=_identity)
    for one in findings:
        if one["level"] in (REVIEW, FAIL):
            one["known"] = listed.get(_identity(one))
    code = max(found["code"], raw_check.CODES[REVIEW] if absent else 0)
    summary = {"path": known["path"], "sha256": known["sha256"], "listed": len(listed)}
    summary |= {"found": len(listed) - len(absent), "absent": len(absent)}
    summary["unexpected"] = sum(1 for one in findings if one.get("known", "") is None)
    marked = found | {"findings": findings, "code": code, "known": summary}
    if code != found["code"]:  # The text of the code 3 is the same for each stage.
        marked["result"] = raw_check.RESULTS[code]
    if "areas" in found:
        areas = dict(found["areas"])
        for one in absent:
            if areas.get(one["area"]) == "pass":
                areas[one["area"]] = REVIEW
        marked["areas"] = areas
    return marked


def to_text(found: dict) -> list[str]:
    """Return the lines of the known findings for a person: the counts, and each unexpected one."""
    known = found["known"]
    lines = [
        f"\nKnown findings: {known['path']} (SHA-256 {known['sha256']})",
        f"  {known['found']} of {known['listed']} found, {known['absent']} absent;"
        f" unexpected findings: {known['unexpected']}",
        "  The exit code comes from all findings: a known finding is not a pass.",
    ]
    return lines + [
        f"  UNEXPECTED {one['level'].upper():6} {one['area']:11} {one['path']}: {one['text']}"
        for one in found["findings"]
        if one.get("known", "") is None
    ]
