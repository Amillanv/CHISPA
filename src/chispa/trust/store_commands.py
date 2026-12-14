"""The command `chispa store-check`: the check of a copy of the store, its comparison with a store
made again from the raw files, and the check of the raw rows against it.

The store to check is a copy: a backup of the store in use, made with the backup API of SQLite
(`docs/contributing.md` 14.6). The command opens each store for a read only, and it writes no file:
the report goes to the screen. A sound file, a rebuild with the same content and raw rows that
agree are three different results: the report gives each one in its own area.
"""

import argparse
import hashlib
import json
import sqlite3
from pathlib import Path

from chispa.trust import store_compare, store_inspect, store_sources
from chispa.trust.raw_check import CODES
from chispa.trust.raw_manifest import FAIL, INFO, REVIEW, Finding, ManifestError
from chispa.trust.store_tables import connect

AREAS = ("database", "comparison", "sources")
NOT_DONE = "The check of the store cannot run."
RESULTS = {
    0: "PASS: each check that ran found no failure and nothing for a person.",
    3: "INCOMPLETE: no failure, but a check is not complete or a person must examine a finding.",
    4: "FAIL: a check found a failure.",
}


def add_command(commands: argparse._SubParsersAction) -> None:
    """Add the command store-check to the command line."""
    check = commands.add_parser(
        "store-check"
    )  # A diagnostic of one stage: `chispa verify` is the command.
    check.add_argument("store", type=Path, help="A backup of the store, made with the SQLite API.")
    rebuilt = "A store that `build --offline` and `fuse` made again from the same raw files."
    check.add_argument("--rebuilt", type=Path, help=rebuilt)
    raw = "The raw folder of the same cutoff: compare each raw row with the store."
    check.add_argument("--raw", type=Path, help=raw)
    check.add_argument("--json", action="store_true", help="Give the report as JSON.")


def run(chosen: argparse.Namespace) -> None:
    """Do the check, give the report, and stop with its exit code: 0, 3 or 4, and 1 if it cannot
    run."""
    try:
        found = check(chosen.store, chosen.rebuilt, chosen.raw)
    except (ManifestError, sqlite3.Error, OSError) as error:
        raise SystemExit(f"{NOT_DONE} {error}") from None
    print(json.dumps(found, indent=1, sort_keys=True) if chosen.json else to_text(found))
    raise SystemExit(found["code"])


def check(store: Path, rebuilt: Path | None, raw: Path | None) -> dict:
    """Return the report of the store, of the comparison and of the raw rows that were asked for."""
    found, inventory = store_inspect.inspect(connect(store))
    report = {"store": _file(store), "inventory": inventory, "rebuilt": None, "sources": None}
    if rebuilt is not None:
        problems, rebuilt_inventory = store_inspect.inspect(connect(rebuilt))
        found += [
            Finding(one.area, f"rebuilt: {one.path}", one.level, one.text) for one in problems
        ]
        problems, report["comparison"] = store_compare.compare(store, rebuilt)
        found += problems
        report["rebuilt"] = _file(rebuilt) | {"inventory": rebuilt_inventory}
    if raw is not None:
        problems, report["sources"] = store_sources.check(store, raw)
        found += problems
    findings = sorted(set(found))
    code = max((CODES[one.level] for one in findings), default=0)
    areas = {area: _area(area, findings) for area in AREAS}
    areas |= {"comparison": areas["comparison"] if rebuilt else "not done: add --rebuilt"}
    areas |= {"sources": areas["sources"] if raw else "not done: add --raw"}
    findings = [one.__dict__ for one in findings]
    return report | {"areas": areas, "findings": findings, "code": code, "result": RESULTS[code]}


def _file(path: Path) -> dict:
    with path.open("rb") as file:
        return {"path": str(path), "sha256": hashlib.file_digest(file, "sha256").hexdigest()}


def _area(area: str, findings: list[Finding]) -> str:
    levels = {one.level for one in findings if one.area == area}
    return FAIL if FAIL in levels else REVIEW if REVIEW in levels else "pass"


def to_text(found: dict) -> str:
    """Return the report as lines for a person."""
    lines = [
        "chispa store-check: a check of a copy of the store. It changes no file.",
        f"Store: {found['store']['path']} (SHA-256 {found['store']['sha256']})",
    ]
    if found["rebuilt"]:
        rebuilt = found["rebuilt"]
        lines.append(f"Rebuilt store: {rebuilt['path']} (SHA-256 {rebuilt['sha256']})")
    for table, facts in found["inventory"]["tables"].items():
        lines.append(f"  {table:12} {facts['rows']:>10} rows  {facts['role']}")
    if comparison := found.get("comparison"):
        for table, result in sorted(comparison["tables"].items()):
            lines.append(f"  compared {table:12} {result['outcome']}")
        for year, result in comparison["fire_grids"].items():
            lines.append(f"  compared fires/{year}.npz {result['outcome']}: {result['text']}")
    if found["sources"]:
        lines += store_sources.to_text(found["sources"])
    lines += [""] + [f"{area.capitalize():11} {status}" for area, status in found["areas"].items()]
    for title, levels in (("Findings", (FAIL, REVIEW)), ("Notes", (INFO,))):
        chosen = [one for one in found["findings"] if one["level"] in levels]
        lines += [f"\n{title} ({len(chosen)}):"] if chosen else []
        lines += [
            f"  {x['level'].upper():6} {x['area']:10} {x['path']}: {x['text']}" for x in chosen
        ]
    return "\n".join([*lines, "", f"Result: {found['result']} Exit code {found['code']}."])
