"""The check of the raw files against a trusted manifest: the command `chispa verify`.

The report has four areas, and each area has its own result:

- Integrity: each anchored file keeps its fingerprint (`raw_integrity.py`).
- Structure: the form of the files with no fingerprint and of the new rows of a log.
- Consistency: two records of one fact agree, for example a mask file and its log.
- Bucket: each object of the public bucket has the MD5 of its local file (`--bucket`).
- Copy: each file of a scope agrees with a second copy from the providers (`--copy`, `raw_copy.py`).

With no copy, authenticity is not checked: the check does not compare a file with its provider.
It writes, deletes, downloads and uploads no file. It does not make or approve a manifest.
"""

import csv
import io
import json
from collections import Counter
from dataclasses import asdict
from pathlib import Path

import numpy as np

from chispa.sources import openmeteo
from chispa.trust import raw_bucket, raw_copy, raw_files, raw_integrity, raw_scope
from chispa.trust import raw_manifest as files
from chispa.trust.raw_manifest import FAIL, INFO, REVIEW, Check, Finding

CODES = {INFO: 0, REVIEW: 3, FAIL: 4}
AREAS = ("integrity", "structure", "consistency", "bucket", "copy")
RESULTS = {
    0: "PASS: each anchored file agrees with the manifest, and each check that ran is complete.",
    3: "INCOMPLETE: no failure, but a check is not complete or a person must examine a finding.",
    4: "FAIL: a check found a failure.",
}
NOT_DONE = "The check cannot run."
AUTHENTICITY = {
    False: "not checked: this command does not compare the files with the providers",
    True: "only for the scope of the copy: a second acquisition, see the area copy",
}


def run(
    root: Path,
    manifest_path: Path,
    approved: str | None,
    bucket_too: bool,
    copy: tuple[Path, Path] | None = None,
) -> dict | str:
    """Do the check. Return the report, or the text of why the check cannot run.

    `copy` is the raw folder of a second copy from the providers and the file of its scope.
    """
    found = checked(root, manifest_path, approved)
    if isinstance(found, str):
        return found
    check, findings, baseline, new = found
    stock = None
    if bucket_too:
        found, stock = raw_bucket.bucket_copy(check)
        findings += found
    copied = None
    if copy is not None:
        try:
            found, copied = raw_copy.compare(check, copy[0], raw_scope.read_scope(copy[1]))
        except files.ManifestError as error:
            return f"{NOT_DONE} {error}"
        findings += found
    return report(check, {"baseline": baseline, "new": new}, findings, stock, copied)


def checked(root: Path, manifest_path: Path, approved: str | None) -> tuple | str:
    """Do the integrity, structure and consistency checks. Return the check, its findings and the
    counts of the files of the manifest and of the new files, or the text of why it cannot run."""
    try:
        check = Check(root, files.read_manifest(manifest_path), files.walk(root))
    except files.ManifestError as error:
        return f"{NOT_DONE} {error}"
    if approved is not None and approved.strip().lower() != check.manifest.sha256:
        text = f"{NOT_DONE} The SHA-256 of the manifest is {check.manifest.sha256}, and the"
        return f"{text} approval record gives {approved}. Do not use this manifest."
    findings, baseline = raw_integrity.anchored(check)
    more, new = raw_integrity.new_files(check)
    return check, findings + more + consistency(check) + _record(check, approved), baseline, new


def _record(check: Check, approved: str | None) -> list[Finding]:
    """Return the findings about the manifest itself."""
    found = []
    if approved is None:
        text = "the SHA-256 of the manifest was not compared with the approval record outside"
        found.append(
            Finding("integrity", "", REVIEW, f"{text} the repository: give it with --sha256")
        )
    if check.manifest.schema == 2 and files.find_parent(check.manifest) is None:
        text = "the parent manifest is not in the folder of the manifest"
        found.append(Finding("integrity", "", REVIEW, text))
    for item in check.manifest.unresolved:
        text = f"unresolved historical difference ({item['kind']}): {item['detail']} Not approved."
        found.append(Finding("integrity", item["path"], INFO, text))
    for change in check.manifest.changes:
        text = f"approved change: {change['reason']} Evidence: {change['evidence']}"
        found.append(Finding("integrity", change["path"], INFO, text))
    return found


def consistency(check: Check) -> list[Finding]:
    """Return the findings of the records that must agree."""
    by_family: dict[str, list[tuple[str, dict]]] = {}
    for name in check.tree.files:
        family, parts = raw_files.family_of(name)
        if family:
            by_family.setdefault(family.name, []).append((name, parts))
    found = []
    for rule in (_masks, _inpe_lists, _open_meteo, _monitor, _part_days):
        try:
            found += rule(check, by_family)
        except (files.Changed, *raw_files.CHECK_ERRORS) as error:
            text = f"the rule {rule.__name__.strip('_')} cannot read a file: {error}"
            found.append(Finding("consistency", "", REVIEW, text))
    return found


def _rows(check: Check, name: str) -> list[list[str]]:
    with files.opened(check.root / name, check.tree.files[name], grows=True) as file:
        return list(csv.reader(io.StringIO(file.read().decode("utf-8"), newline="")))[1:]


def _masks(check: Check, by_family: dict) -> list[Finding]:
    """Each scan of a live mask file must have a row in the mask log of its day (written first)."""
    found = []
    for name, parts in sorted(by_family.get("live_mask", [])):
        log = f"live/goes_mask/{parts['day']}.csv"
        if log not in check.tree.files:
            found.append(Finding("consistency", name, FAIL, f"the log {log} is absent"))
            continue
        with files.opened(check.root / name, check.tree.files[name]) as file:
            times = [str(time) for time in np.load(file, allow_pickle=False)["times"]]
        rows = [row[0] for row in _rows(check, log) if row]
        logged = set(rows)
        if extra := sorted(set(times) - logged):
            text = f"scans with no row in {log}: {len(extra)}, the first {extra[0]}"
            found.append(Finding("consistency", name, FAIL, text))
        if repeated := len(times) - len(set(times)):
            text = f"scans that are in the file two or more times: {repeated}"
            found.append(Finding("consistency", name, REVIEW, text))
        if again := len(rows) - len(logged):
            text = f"rows of the log for a scan that has a row before them: {again}"
            found.append(Finding("consistency", log, REVIEW, text))
        if gaps := sorted(logged - set(times)):
            text = f"scans of {log} with no mask: {len(gaps)}, the first {gaps[0]}"
            found.append(Finding("consistency", name, REVIEW, text))
    return found


def _inpe_lists(check: Check, by_family: dict) -> list[Finding]:
    """Each file in the list of a day must be kept, and each kept file must be in its list."""
    listed = {
        f"live/inpe_files/{parts['day']}/{row[0]}.gz"
        for name, parts in by_family.get("live_inpe_list", [])
        for row in _rows(check, name)
        if row
    }
    kept = {name for name, _ in by_family.get("live_inpe_file", [])}
    text = "the list of its day has this file, but the file is absent"
    found = [Finding("consistency", name, FAIL, text) for name in sorted(listed - kept)]
    text = "the file is not in the list of its day: a pass stopped after the file was written"
    return found + [Finding("consistency", name, REVIEW, text) for name in sorted(kept - listed)]


def _open_meteo(check: Check, by_family: dict) -> list[Finding]:
    """Each request file must have its answer. An answer with no request file has no reader."""
    asked = {name.removesuffix(openmeteo.ASKED) for name, _ in by_family.get("openmeteo_asked", [])}
    answers = {name.removesuffix(".json") for name, _ in by_family.get("openmeteo", [])}
    text = "the request file has no answer file"
    found = [
        Finding("consistency", name + openmeteo.ASKED, FAIL, text)
        for name in sorted(asked - answers)
    ]
    if alone := len(answers - asked):
        text = f"{alone} answers have no request file: no code reads them (docs/sources.md 8.4)"
        found.append(Finding("consistency", "openmeteo/", INFO, text))
    return found


def _monitor(check: Check, by_family: dict) -> list[Finding]:
    """A folder of the Monitor map is complete only with its file `published.json`."""
    folders = {name.rsplit("/", 1)[0] for name, _ in by_family.get("monitor", [])}
    marked = {name.rsplit("/", 1)[0] for name, _ in by_family.get("monitor_times", [])}
    text = "the folder has tiles and no published.json: a download stopped or is in progress"
    return [
        Finding("consistency", folder + "/", REVIEW, text) for folder in sorted(folders - marked)
    ]


def _part_days(check: Check, by_family: dict) -> list[Finding]:
    """The weather part and the wind part of a month in progress must have the same days."""
    found = []
    for name, _ in by_family.get("weather_part", []):
        wind = "wind/" + name.split("/", 1)[1]
        if wind not in check.tree.files:
            continue
        days = []
        for path, family in ((name, "weather_part"), (wind, "wind_part")):
            with files.opened(check.root / path, check.tree.files[path]) as file:
                days.append(raw_files.days_of(raw_files.FAMILY[family], file))
        if days[0] != days[1]:
            text = f"the weather part has {days[0]} days, and the wind part {days[1]}"
            found.append(Finding("consistency", name, REVIEW, text))
    return found


def report(
    check: Check,
    counts: dict[str, Counter],
    findings: list[Finding],
    stock: dict | None,
    copied: dict | None = None,
) -> dict:
    """Return the report as plain data. The same files give the same report."""
    findings = sorted(set(findings))
    areas = {area: _area(area, findings) for area in AREAS}
    if stock is None:
        areas["bucket"] = "not done: add --bucket"
    if copied is None:
        areas["copy"] = "not done: add --copy and --scope"
    code = max((CODES[finding.level] for finding in findings), default=0)
    manifest = check.manifest
    return {
        "manifest": {
            "path": str(manifest.path),
            "sha256": manifest.sha256,
            "schema": manifest.schema,
            "created_at": manifest.created_at.isoformat(),
            "dataset_path": manifest.dataset_path,
        },
        "raw_folder": {"path": str(check.root), "files": len(check.tree.files)},
        "baseline": {
            "entries": len(manifest.files),
            "accounted": dict(sorted(counts["baseline"].items())),
        },
        "not_in_manifest": dict(sorted(counts["new"].items())),
        "areas": areas,
        "authenticity": AUTHENTICITY[copied is not None],
        "bucket": stock,
        "copy": copied,
        "findings": [asdict(finding) for finding in findings],
        "code": code,
        "result": RESULTS[code],
    }


def _area(area: str, findings: list[Finding]) -> str:
    """Return fail, review or pass for one area of the report."""
    levels = {finding.level for finding in findings if finding.area == area}
    return FAIL if FAIL in levels else REVIEW if REVIEW in levels else "pass"


def to_json(found: dict) -> str:
    """Return the report as JSON with a fixed sequence of keys."""
    return json.dumps(found, indent=1, sort_keys=True, ensure_ascii=False)


def to_text(found: dict) -> str:
    """Return the report as lines for a person."""
    manifest, baseline = found["manifest"], found["baseline"]
    lines = [
        "chispa verify: a check of the raw files against a trusted manifest. It changes no file.",
        f"Manifest: {manifest['path']}",
        f"Manifest schema {manifest['schema']}, made {manifest['created_at']}",
        f"Manifest SHA-256: {manifest['sha256']}",
        f"Raw folder: {found['raw_folder']['path']} ({found['raw_folder']['files']} files)",
        f"Baseline entries: {sum(baseline['accounted'].values())} of {baseline['entries']}"
        + " accounted for: "
        + ", ".join(f"{key} {value}" for key, value in baseline["accounted"].items()),
        "Files not in the manifest: "
        + (
            ", ".join(f"{key} {value}" for key, value in found["not_in_manifest"].items()) or "none"
        ),
        "An unanchored file has no approved fingerprint: the check does not say it is correct.",
        "",
    ]
    lines += [f"{area.capitalize():13} {status}" for area, status in found["areas"].items()]
    lines += [f"{'Authenticity':13} {found['authenticity']}"]
    if found["bucket"]:
        lines.append(f"Bucket: {json.dumps(found['bucket'], sort_keys=True)}")
    if found["copy"]:
        lines += raw_copy.to_text(found["copy"])
    for title, levels in (("Findings", (FAIL, REVIEW)), ("Notes", (INFO,))):
        # The copy area has its own lines above: one line for each file would be thousands.
        chosen = [x for x in found["findings"] if x["level"] in levels and x["area"] != "copy"]
        lines += [f"\n{title} ({len(chosen)}):"] if chosen else []
        lines += [
            f"  {one['level'].upper():6} {one['area']:11} {one['path']}: {one['text']}"
            for one in chosen
        ]
    return "\n".join([*lines, "", f"Result: {found['result']} Exit code {found['code']}."])
