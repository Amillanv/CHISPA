"""The wide tables of a task: one row for each model and each year, with one column for each
measure.

The table `scores` has one row for each value of a model. The growth forecast has a different table
(`forecast.csv` of each year): one row for each question, window and size of front, with the AUC of
each value in its own column. The section `table` of a task of the protocol gives the file and the
column of each measure, and the field `row` of each model gives the values of its key columns. This
module makes the second rows in that form from the second scores (`model_scores.py`), and compares
each cell with the published table. `docs/method.md` 11.47 gives the rules.
"""

import csv
from pathlib import Path

from chispa.trust.model_check.model_case import Case, result
from chispa.trust.model_check.model_protocol import EXACT, NUMERICAL
from chispa.trust.raw_manifest import read_bytes

MEASURES = {"expected": "expected", "brier_skill": "brier_skill", "average_precision": "share"}


def rows(case: Case, label: str, model: dict, of_value: dict) -> list[dict]:
    """Return the second rows of one model: one for each year, in the form of the table."""
    columns, decimals = case.task["table"]["columns"], case.protocol["decimals"]
    found = []
    for year in case.years:
        own = of_value["model"][year]
        row = {"year": str(year), "model": label} | {k: str(v) for k, v in model["row"].items()}
        row |= {columns["rows"]: own["rows"], columns["yes"]: own["yes"]}
        for name, place in MEASURES.items():
            if name in columns:
                value = own.get(name)
                row[columns[name]] = None if value is None else round(value, decimals[place])
        for value, column in columns["auc"].items():
            auc = of_value[value][year]["auc"] if value in of_value else None
            row[column] = None if auc is None else round(auc, decimals["auc"])
        found.append(row)
    return found


def scored(case: Case, rows: list[dict]) -> set[tuple[str, str]]:
    """Return each (model, value) with a score: an AUC in the column of the value (M8)."""
    columns = case.task["table"]["columns"]["auc"]
    return {
        (row["model"], value)
        for row in rows
        for value, name in columns.items()
        if row.get(name) is not None
    }


def compare(case: Case, second: list[dict], folder: Path) -> dict:
    """Compare each column of each second row with the published row of the same key."""
    spec, printed = case.task["table"], case.protocol["tolerances"]["printed"]
    failures, numerical, cells = [], 0, 0
    for year in case.years:
        text = read_bytes(folder / str(year) / spec["file"]).decode()
        published = list(csv.DictReader(text.splitlines()))
        mine = [row for row in second if row["year"] == str(year)]
        names = [name for name in mine[0] if name not in ("year", "model")] if mine else []
        keys = [name for name in names if name in case.task["models"][mine[0]["model"]]["row"]]
        found = {tuple(row[name] for name in keys): row for row in published}
        if len(found) != len(published):
            failures.append(f"{year}/{spec['file']}: a key is in the table two times or more")
        for row in mine:
            other = found.pop(tuple(row[name] for name in keys), None)
            if other is None:
                failures.append(f"{year}/{spec['file']}: no published row {row['model']}")
                continue
            for name in names:
                cells += 1
                kind = _same(row[name], other.get(name, ""), printed.get(name, 0.0))
                numerical += kind == NUMERICAL
                if kind is None:
                    text = f"{year} {row['model']} {name}: the table has {other.get(name)}"
                    failures.append(f"{text}, the second scores give {row[name]}")
        failures += [
            f"{year}/{spec['file']}: a row that the protocol does not give: {one}" for one in found
        ]
    notes = [f"{cells} cells compared; {numerical} cells agree in a tolerance only"]
    return result(failures, notes, NUMERICAL if numerical else EXACT)


def _same(value: object, text: str, tolerance: float) -> str | None:
    """Return EXACT or NUMERICAL if a second value gives the published text, else None."""
    if value is None or text == "":
        return EXACT if value is None and text == "" else None
    if isinstance(value, str):
        return EXACT if value == text else None
    difference = abs(float(value) - float(text))
    return EXACT if difference == 0 else NUMERICAL if difference <= tolerance else None
