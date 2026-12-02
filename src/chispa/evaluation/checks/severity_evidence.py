"""The evidence of the severity, in the form that `chispa model-check --severity` reads.

`chispa severity --year Y --evidence DIR` writes it (`docs/method.md` 11.47). The severity has no
fit: its check makes the points again from the facts, and the tables `severity` and
`severity_rank` again from the points and the outcome (section 11.14). This module writes one row
for each alert at the evaluation time, as `severity.year_rows` makes it: the facts, the points of
each part, the severity, the outcome and the days after. DIR/<year>.csv has the rows, and
DIR/<year>.json has their SHA-256 and what made them. It changes no table.
"""

import csv
import hashlib
import json
from pathlib import Path

from chispa import config
from chispa.evaluation import evidence
from chispa.evaluation.checks import severity as severity_check
from chispa.parts import severity

KIND = "chispa severity evidence"
KEY = ("year", "alert", "moment_h")
FACTS = ("detections", "max_frp_mw", "extent_km", "advance_m", "cover", "people_near")
FACTS += ("protected_km", "indigenous_km")
PARTS = ("power", "extent", "advance", "cover", "people", "land")  # `severity.score`.
COLUMNS = (*KEY, *FACTS, *(f"points_{part}" for part in PARTS), "severity", "area_ha", "days_after")


def run(year: int, folder: Path) -> str:
    """Write the evidence of the severity of one year into a folder, and return one line."""
    rows_path, head_path = folder / f"{year}.csv", folder / f"{year}.json"
    if rows_path.exists() or head_path.exists():
        raise SystemExit(f"{rows_path} exists. Give a different folder.")
    rows = severity_check.year_rows(year, config.STORE_PATH, config.RAW_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    with rows_path.open("x", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(COLUMNS)
        writer.writerows(line(year, row) for row in rows)
    head = {"kind": KIND, "version": 1, "year": year, "rows": len(rows), "key": list(KEY)}
    head["sha256"] = hashlib.sha256(rows_path.read_bytes()).hexdigest()
    with config.STORE_PATH.open("rb") as file:
        store = hashlib.file_digest(file, "sha256").hexdigest()
    head["provenance"] = evidence.provenance([]) | {"store": store}
    head_path.write_text(json.dumps(head, indent=1, sort_keys=True) + "\n")
    return f"The evidence of the severity of {year} is in {folder}."


def line(year: int, row: dict) -> list[str]:
    """Return the cells of one alert: its key, its facts, the points of the code and the outcome."""
    _, parts = severity.score(row)
    values = [year, row["alert"], config.ALERT_SECOND_MOMENT_H, *(row[name] for name in FACTS)]
    values += [parts[name] for name in PARTS]
    values += [row["severity"], row["area_ha"], row["days_after"]]
    return [_text(value) for value in values]


def _text(value: object) -> str:
    """Return a cell: no text for no value, and each float with all its digits."""
    if value is None:
        return ""
    return repr(float(value)) if isinstance(value, float) else str(value)
