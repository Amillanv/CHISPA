"""The command `chispa fusion-check`: the check of the fusion, of the replay at a time and of the
mapped fires of a copy of the store, with second implementations of the written rules.

Three results stay apart (`docs/contributing.md` 14.6). The reading of the code must give the same
events, alerts, merges and fires as the store: a difference is a failure of the agreement with the
current code. The frozen written reading can differ where a written rule has two readings: such a
difference is a rule finding for the owner, not a failure and not a pass. The variants measure
the effect of an assumption: they are facts, not tests. The command opens the store for a read
only, and it writes no file: the report goes to the screen.
"""

import argparse
import hashlib
import json
import sqlite3
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from chispa.trust import fusion_events, fusion_fires, fusion_replay, fusion_times
from chispa.trust.raw_check import CODES
from chispa.trust.raw_manifest import FAIL, INFO, REVIEW, Finding, ManifestError
from chispa.trust.raw_scope import EXACT, UNEXPLAINED
from chispa.trust.store_commands import RESULTS
from chispa.trust.store_tables import connect

NOT_DONE = "The check of the fusion cannot run."
WORKERS, FIRE_WORKERS = 6, 2  # Processes at one time: a year of fires needs some GB.
GOES_DOUBLE_YEAR = 2025  # FIRMS gives GOES-16 and GOES-19 on 6 and 7 April 2025 (method 11.2).
YEARS = "SELECT DISTINCT CAST(substr(available_at, 1, 4) AS INTEGER) FROM detections ORDER BY 1"
SIZES = "SELECT substr(available_at, 1, 4), COUNT(*) FROM detections GROUP BY 1"
FIRE_YEARS = "SELECT DISTINCT year FROM fires ORDER BY year"
MEASURES = ("current", "written")  # The readings with a test; the other variants are measures.


def add_command(commands: argparse._SubParsersAction) -> None:
    """Add the command fusion-check to the command line."""
    check = commands.add_parser(
        "fusion-check", help="Do a check of the fusion, the replay and the fires of a store copy."
    )
    check.add_argument("store", type=Path, help="A backup of the store, made with the SQLite API.")
    check.add_argument("--raw", type=Path, required=True, help="The raw folder of the same cutoff.")
    check.add_argument("--json", action="store_true", help="Give the report as JSON.")


def run(chosen: argparse.Namespace) -> None:
    """Do the check, give the report, and stop with its exit code: 0, 3 or 4, and 1 if it cannot
    run."""
    try:
        found = check(chosen.store, chosen.raw)
    except (ManifestError, sqlite3.Error, OSError) as error:
        raise SystemExit(f"{NOT_DONE} {error}") from None
    print(json.dumps(found, indent=1, sort_keys=True) if chosen.json else to_text(found))
    raise SystemExit(found["code"])


def check(store: Path, raw: Path) -> dict:
    """Return the report of the events, the replay, the variants, the fires and the times."""
    connection = connect(store)
    years = [year for (year,) in connection.execute(YEARS)]
    follow = fusion_times.followed(connection, raw)
    chosen = fusion_replay.samples(connection, years, follow["times before the publication"])
    sizes = {int(year): count for year, count in connection.execute(SIZES)}
    work = tasks(store, years, chosen["times"], follow["ids"], sizes)
    with ProcessPoolExecutor(WORKERS) as pool:
        done = list(pool.map(fusion_events.run, work))
    fire_work = [
        {"store": str(store), "raw": str(raw), "year": year}
        for (year,) in connection.execute(FIRE_YEARS)
    ]
    with ProcessPoolExecutor(FIRE_WORKERS) as pool:
        burned = list(pool.map(fusion_fires.run, fire_work))
    report = {
        "store": _file(store),
        "raw": str(raw),
        "sample": chosen,
        "variants": {name: _variant(name) for name in fusion_events.VARIANTS},
        "events": _by_variant(done),
        "fires": {str(one["year"]): one for one in burned},
        "times": {
            "followed": follow["ids"],
            "goes view": fusion_times.goes_view(raw),
            "detections available in the next year": fusion_times.two_years(connection),
        },
    }
    findings = sorted(set(_findings(report)))
    code = max((CODES[one.level] for one in findings), default=0)
    findings = [one.__dict__ for one in findings]
    return report | {"findings": findings, "code": code, "result": RESULTS[code]}


def tasks(store: Path, years: list, chosen: dict, follow: dict, sizes: dict) -> list[dict]:
    """Return one task for each variant and unit, the largest first."""
    work = []
    for variant in fusion_events.VARIANTS:
        units = {"one_fusion": [years], "goes_one": [[GOES_DOUBLE_YEAR]]}.get(
            variant, [[year] for year in years]
        )
        for unit in (one for one in units if set(one) <= set(years)):
            task = {"store": str(store), "years": unit, "variant": variant}
            if variant == "current":
                start, end = (fusion_replay.seconds(t) for t in fusion_replay.bounds(unit))
                task |= {"times": fusion_replay.of_unit(chosen, start, end), "follow": follow}
            work.append(task)
    return sorted(work, key=lambda task: -sum(sizes.get(year, 0) for year in task["years"]))


def _variant(name: str) -> dict:
    reading, order = fusion_events.VARIANTS[name]
    return {"reading": reading, "sequence of equal times": order}


def _by_variant(done: list[dict]) -> dict:
    """Return the results of each variant by unit, and the sum of the effect of each variant."""
    found: dict[str, dict] = {}
    for result in done:
        unit = "-".join(str(year) for year in result["years"])
        found.setdefault(result["variant"], {"units": {}})["units"][unit] = result
    for variant in found.values():
        total = Counter()
        for result in variant["units"].values():
            total.update({k: v for k, v in result["effect"].items() if isinstance(v, int)})
        variant["effect"] = dict(sorted(total.items()))
    return found


def _findings(report: dict) -> list[Finding]:
    """The failures of the reading of the code, the rule findings of the written reading, the
    failures of the replay and of the fires, and the measures as notes."""
    found, units = [], report["events"].get("current", {"units": {}})["units"]
    for name, variant in report["events"].items():
        for unit, result in variant["units"].items():
            agrees = units.get(unit, {}).get("outcome") == EXACT
            found += _event_findings(name, unit, result, agrees)
    for year, result in report["fires"].items():
        found += _fire_findings(year, result)
    view = report["times"]["goes view"]
    moved = view["scans available earlier than with the NOAA time (seconds)"]
    text = f"{moved['scans']} live mask scans have another time than with the NOAA time (8.10)"
    found.append(Finding("times", "goes view", INFO, text))
    return found


def _event_findings(name: str, unit: str, result: dict, agrees: bool) -> list[Finding]:
    """A written difference is a rule finding only where the reading of the code agrees with the
    store for the same unit (policy section 6)."""
    effect, path = result["effect"], f"{name} {unit}"
    counts = ", ".join(f"{n} {kind}" for kind, n in sorted(result["counts"].items()))
    found = []
    differs = result["outcome"] == UNEXPLAINED
    if differs and (name == "current" or (name == "written" and not agrees)):
        text = f"{UNEXPLAINED}: {counts} (difference SHA-256 {result['difference_sha256']})"
        found.append(Finding("events", path, FAIL, text))
    elif differs and name == "written":
        text = f"RULE FINDING: the frozen written reading differs: {counts}"
        found.append(Finding("events", path, REVIEW, text))
    elif name not in MEASURES:
        moved = effect["detections in an event with other members"]
        text = f"{moved} of {effect['detections']} detections in an event with other members"
        found.append(Finding("measures", path, INFO, text))
    for category, one in sorted(result.get("replay", {}).items()):
        if one["times with a difference"]:
            text = f"{one['times with a difference']} of {one['times']} {category} times differ"
            found.append(Finding("replay", unit, FAIL, text))
    for kind, one in sorted(result.get("followed", {}).items()):
        text = f"{kind}: {one['started an event']} started an event, "
        text += f"{one['raised an alert']} raised an alert, of {one['detections']} detections"
        early = kind == fusion_times.EARLY and (one["started an event"] or one["raised an alert"])
        found.append(Finding("times", unit, REVIEW if early else INFO, text))
    return found


def _fire_findings(year: str, result: dict) -> list[Finding]:
    found, path = [], f"fires {year}"
    for reading in ("code", "written"):
        other = result[reading]["pixels in a fire with other pixels"]
        if other:
            text = f"{UNEXPLAINED}: {reading} reading: {other} pixels in a fire with other pixels"
            found.append(Finding("fires", path, FAIL, text))
    if pixels := result["written"]["pixels of a tie"]:
        ties = result["written"]["scars with a tie"]
        text = f"RULE FINDING: {ties} scars with a tie, {pixels} pixels with no written fire"
        found.append(Finding("fires", path, REVIEW, text))
    count = result["counted fires"]
    if count["second grouping"] != count["table"]:
        mine, table = count["second grouping"], count["table"]
        text = f"{UNEXPLAINED}: {mine} counted fires; the table has {table}"
        found.append(Finding("fires", path, FAIL, text))
    return found


def _file(path: Path) -> dict:
    with path.open("rb") as file:
        return {"path": str(path), "sha256": hashlib.file_digest(file, "sha256").hexdigest()}


def to_text(found: dict) -> str:
    """Return the report as lines for a person."""
    lines = [
        "chispa fusion-check: a check of the fusion, the replay and the fires. It changes no file.",
        f"Store: {found['store']['path']} (SHA-256 {found['store']['sha256']})",
        f"Replay sample: {found['sample']['distinct times']} times, seed {found['sample']['seed']}",
    ]
    for name, variant in found["events"].items():
        effect = variant["effect"]
        lines.append(
            f"  {name:14} {effect['detections in an event with other members']:>8} of"
            f" {effect['detections']} detections in another event,"
            f" {effect['detections with another level after them']} with another level"
        )
    for year, one in found["fires"].items():
        code, written = one["code"], one["written"]
        lines.append(
            f"  fires {year}: {code['pixels in a fire with other pixels']} pixels differ (code),"
            f" {written['scars with a tie']} scars with a tie"
        )
    for title, levels in (("Findings", (FAIL, REVIEW)), ("Notes", (INFO,))):
        chosen = [one for one in found["findings"] if one["level"] in levels]
        lines += [f"\n{title} ({len(chosen)}):"] if chosen else []
        lines += [
            f"  {x['level'].upper():6} {x['area']:8} {x['path']}: {x['text']}" for x in chosen
        ]
    return "\n".join([*lines, "", f"Result: {found['result']} Exit code {found['code']}."])
