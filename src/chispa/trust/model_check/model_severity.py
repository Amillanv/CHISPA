"""The check T4: the severity (`docs/method.md` 11.14) again from the facts of each alert.

`chispa severity --year Y --evidence DIR` writes the rows of a year (`evaluation/checks/
severity_evidence.py`): the facts, the points of each part and the severity of each alert at the
evaluation time, and its outcome. The severity has no fit: M2 to M8 do not apply to it. This check
makes the points again from the facts with the rules of the section `severity` of the protocol
(`independent/severity.py`), and compares them with the points of the code. Then it makes the
tables `severity` and `severity_rank` again from the second points, and `severity_inputs` of the
development year, and compares each cell with the published table. The steps of a measured part
must be the percentiles of the development year. The facts and the outcome are reproduction only:
no second implementation makes them. It reads files only.
"""

import csv
import hashlib
import json
from pathlib import Path

import numpy as np

from chispa.trust.independent import scores
from chispa.trust.independent.severity import points
from chispa.trust.model_check import model_results
from chispa.trust.model_check.model_case import not_checked, result
from chispa.trust.model_check.model_protocol import EXACT, NUMERICAL
from chispa.trust.raw_manifest import read_bytes

KIND = "chispa severity evidence"
EXAMPLES = 5  # The rows that a failure of the points gives as examples.


def check(folder: Path, results: Path, spec: dict, data: dict | None) -> dict:
    """Return the outcome of each year of the section `severity` of the protocol."""
    found = {}
    for year in spec["years"]:
        if not (folder / f"{year}.csv").exists():
            found[str(year)] = not_checked(f"not checked: {folder} has no rows of {year}")
            continue
        rows, failures, notes = read_rows(folder, year, data)
        second, more, kind = second_points(rows, spec)
        tables = {"severity": class_rows(rows, second, spec)}
        tables["severity_rank"] = rank_rows(rows, second, spec)
        if year == spec["development_year"]:
            tables["severity_inputs"] = input_rows(rows, spec)
            more += _steps(tables["severity_inputs"], spec)
        compared = model_results.compare(tables, results / str(year), spec)
        failures += more + compared["failures"]
        found[str(year)] = result(failures, notes + compared["notes"], kind) | {"rows": tables}
    return found


def read_rows(folder: Path, year: int, data: dict | None) -> tuple[list[dict], list, list]:
    """Return the rows of a year, the failures of their head and the notes of what made them."""
    head = json.loads(read_bytes(folder / f"{year}.json"))
    text = read_bytes(folder / f"{year}.csv")
    rows = [_row(cells) for cells in csv.DictReader(text.decode().splitlines())]
    failures, made = [], head["provenance"]
    if head.get("kind") != KIND or head.get("year") != year:
        failures.append(f"{year}.json is not the head of the severity rows of {year}")
    if head.get("sha256") != hashlib.sha256(text).hexdigest() or head.get("rows") != len(rows):
        failures.append(f"{year}.csv is not the file that its head names")
    notes = [f"{len(rows)} alerts; made by the code {made['code_sha256'][:12]}"]
    notes[0] += f", the configuration {made['config_hash']} and the store {made['store'][:12]}"
    if data is None:
        notes.append("not checked: the store of the rows needs an approved data baseline")
    elif made["store"] not in json.dumps(data.get("sources", {})):
        failures.append(f"the store {made['store'][:12]} is not the store of the data baseline")
    return rows, failures, notes


def _row(cells: dict) -> dict:
    """Return one row: no value for an empty cell, the land cover as a name, else a number."""
    return {
        name: (text or None) if name == "cover" else (None if text == "" else float(text))
        for name, text in cells.items()
    }


def second_points(rows: list[dict], spec: dict) -> tuple[list[float], list[str], str]:
    """Return the second severity of each row, the failures where the points of the code differ by
    more than the tolerance, and EXACT or NUMERICAL."""
    parts, tolerance = spec["parts"], spec["tolerance"]
    second, wrong, same = [], [], True
    for row in rows:
        own = points(row, spec)
        mine = [own[part] for part in parts] + [sum(own.values())]
        code = [row[f"points_{part}"] for part in parts] + [row["severity"]]
        if any(abs(one - other) > tolerance for one, other in zip(mine, code, strict=True)):
            wrong.append(f"alert {int(row['alert'])}: the code {code}, the second {mine}")
        same = same and mine == code
        second.append(mine[-1])
    failures = [f"{len(wrong)} of {len(rows)} alerts: the second points differ"] if wrong else []
    return second, failures + wrong[:EXAMPLES], EXACT if same else NUMERICAL


def class_rows(rows: list[dict], second: list[float], spec: dict) -> list[dict]:
    """Return the rows of the table `severity`: for each class of the second severity, the
    alerts that match a fire, their area, and the matched alerts with a later detection."""
    areas = np.array([row[spec["outcome"]] for row in rows], dtype=float)
    days = np.array([row[spec["after"]] for row in rows], dtype=float)
    value, places = np.array(second, dtype=float), spec["decimals"]
    classes = [(label, (value >= low) & (value < high)) for low, high, label in spec["classes"]]
    found = []
    for label, part in (*classes, ("all", np.ones(len(rows), dtype=bool))):
        hit = part & (areas > 0)
        later = hit & (days > 0)
        row = {"severity": label, "alerts": int(part.sum()), "alerts_matched": int(hit.sum())}
        row["matched_share"] = model_results.share(hit.sum(), part.sum(), places["share"])
        for name, chosen in (("area_ha", areas[hit]), ("days_after", days[later])):
            row[f"{name}_median"] = model_results.percentile(chosen, 50, places["percentile"])
            row[f"{name}_p90"] = model_results.percentile(chosen, 90, places["percentile"])
        row["detected_after"] = int(later.sum())
        found.append(row)
    return found


def rank_rows(rows: list[dict], second: list[float], spec: dict) -> list[dict]:
    """Return the rows of the table `severity_rank`: for each measure, its rank correlation with
    the area, its separation of the matched alerts, and its rank correlation among them. A measure
    uses only the alerts where it has a value."""
    areas = np.array([row[spec["outcome"]] for row in rows], dtype=float)
    places, found = spec["decimals"], []
    for name in spec["measures"]:
        own = second if name == "severity" else [row[name] for row in rows]
        values = np.array([np.nan if one is None else one for one in own], dtype=float)
        known = ~np.isnan(values)
        value, area = values[known], areas[known]
        matched = area > 0
        row = {"measure": name, "alerts": int(known.sum()), "alerts_matched": int(matched.sum())}
        row["rank_correlation"] = _round(scores.rank_correlation(value, area), places["rank"])
        row["match_separation"] = _round(scores.auc(value, matched), places["share"])
        among = scores.rank_correlation(value[matched], area[matched])
        row["rank_correlation_matched"] = _round(among, places["rank"])
        found.append(row)
    return found


def input_rows(rows: list[dict], spec: dict) -> list[dict]:
    """Return the rows of the table `severity_inputs`: the percentiles of each measured part, from
    the alerts with a value larger than zero."""
    found = []
    for part in spec["measured"]:
        fact = spec["steps"][part]["fact"]
        values = np.array([row[fact] for row in rows if (row[fact] or 0) > 0], dtype=float)
        row = {"input": spec["steps"][part]["input"], "alerts": len(rows)}
        row["alerts_with_a_value"] = len(values)
        for one in spec["percentiles"]:
            row[f"p{one}"] = model_results.percentile(values, one, spec["decimals"]["percentile"])
        found.append(row)
    return found


def _steps(inputs: list[dict], spec: dict) -> list[str]:
    """Return a failure for each measured part whose steps are not the percentiles of the
    development year (method 11.14)."""
    failures = []
    for part, row in zip(spec["measured"], inputs, strict=True):
        found = [row[f"p{one}"] for one in spec["percentiles"]]
        if found != list(spec["steps"][part]["steps"]):
            text = f"the steps of {part} are {spec['steps'][part]['steps']}"
            failures.append(f"{text}; the percentiles of the development year give {found}")
    return failures


def _round(value: float | None, decimals: int) -> float | None:
    return None if value is None else round(value, decimals)
