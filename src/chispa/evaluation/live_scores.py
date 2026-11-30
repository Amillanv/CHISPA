"""The scores of the saved live answers: what each part said for an alert, against what came.

An answer file (`answers/alert_answers.py`) has the answer of each part as an alert of now got it.
No model has read it. When the Monitor map has the outcome of the alert, the pool has the row of
the alert with that outcome (`pool.read_after`). This module joins the two by the first detection
of the alert, and it scores the answers of each model with the measures of the table `scores`. An
answer that we made late is apart: a person did not have it at the moment. `chispa score` makes
the table `scores_live` of each year with answers (`docs/method.md` section 11.45).
"""

import json
from datetime import datetime
from pathlib import Path

import numpy as np

from chispa import config, parts
from chispa.answers import alert_answers
from chispa.evaluation import scores
from chispa.evaluation.report import write_summary, write_tables
from chispa.inputs import pool
from chispa.parts import fit as models

LIVE, LATE = "live answers", "live answers, late"
# The name of each kind of value of a saved answer in the table.
VALUES = {models.PERCENTAGE: "percentage", models.RANK: "rank"}
# What names an alert at a moment in a row of the pool, and in a saved answer.
OF_ROW = ("first_available", "first_observed", "first_lat", "first_lon", "moment_h")
OF_ANSWER = ("first_available_at", "first_observed_at", "first_lat", "first_lon", "moment_h")


def read_answers(folder: Path) -> list[dict]:
    """Return the saved answers of one year that have a row. A moment with no row has the
    reason in the place of the answers of the parts: it has no value to score."""
    found = [json.loads(path.read_text()) for path in sorted(folder.glob("*.json"))]
    return [one for one in found if "parts" in one]


def name_of(available: float, observed: float, lat: float, lon: float, moment: str) -> tuple:
    """Return what names an alert at a moment: its first detection, as in the name of an answer
    file (`answers.path_of`). No id of the store is in it: an id can go to a different alert."""
    return int(available), int(observed), round(lat, 5), round(lon, 5), moment


def late(answer: dict) -> bool:
    """Return True for an answer that we made later after its moment than the limit of
    `config.py`."""
    made, moment = (datetime.fromisoformat(answer[name]) for name in ("made_at", "moment_at"))
    return made - moment > config.ANSWERS_LATE


def joined(saved: list[dict], rows: list[dict]) -> list[dict]:
    """Return each row of the pool that has a saved answer, with that answer in the field
    `answer`. A row of the pool has the outcome. An answer with no row has no outcome yet, or
    its alert is not an alert in the store of now."""
    of = {}
    for one in saved:
        times = [datetime.fromisoformat(one[name]).timestamp() for name in OF_ANSWER[:2]]
        of[name_of(*times, *(one[name] for name in OF_ANSWER[2:]))] = one
    named = ((row, name_of(*(row[name] for name in OF_ROW))) for row in rows)
    return [row | {"answer": of[name]} for row, name in named if name in of]


def groups_of(part: object, key: object, rows: list[dict]) -> dict[tuple, list]:
    """Return the rows of the question of one model with a value in their saved answer, and
    that value. They are apart by the role (in time or late), the mark of the saved part that
    gave the answer, and the kind of the value. The question is that of a live alert: the
    confidence reads the mark of the detections, and not the map."""
    found: dict[tuple, list] = {}
    for row in getattr(part, "asked_live", part.asked)(rows, key):
        answer = row["answer"]["parts"].get(part.NAME)
        if not answer or "no_answer" in answer:
            continue
        role = LATE if late(row["answer"]) else LIVE
        for kind, value in part.saved_values(answer, key).items():
            found.setdefault((role, answer["model"], kind), []).append((row, value))
    return found


def model_rows(part: object, key: object, rows: list[dict], saved: dict) -> list[dict]:
    """Return the rows of the table for one model of a part: for each group of `groups_of`, its
    saved values against the outcomes. The rows with a rank also have each baseline. The Brier
    skill score needs the base rate of the fit: only the saved part of now has it."""
    table = []
    for (role, mark, kind), pairs in groups_of(part, key, rows).items():
        of, value = [row for row, _ in pairs], np.array([value for _, value in pairs])
        head = {"part": part.NAME, "model": part.label(key), "role": role, "mark": mark}
        yes, level = part.outcomes(of, key), scores.NO_LEVEL
        if kind == models.PERCENTAGE:
            same = mark == saved["mark"]
            constant = saved["models"][part.name_of(key)]["base_rate"] if same else None
            level = scores.level(value, yes, constant)
        table.append(head | {"value": VALUES[kind]} | scores.measures(value, yes) | level)
        for name, field in scores.baselines(part, key).items() if kind == models.RANK else ():
            other = scores.measures(scores.baseline_values(field, saved, of), yes)
            table.append(head | {"value": name} | other | scores.NO_LEVEL)
    for row in table:
        row["auc"] = None if row["auc"] is None else round(row["auc"], 4)
    return table


def tables(answers_dir: Path, pool_dir: Path) -> tuple[dict[int, list[dict]], list[str]]:
    """Return the table of each year with saved answers, and one line for each year."""
    fitted = alert_answers.load_parts()
    old = sorted(name for name, saved in fitted.items() if saved is None)
    if old:
        raise RuntimeError(f"No saved part of now: {', '.join(old)}. Run `chispa fit` first.")
    folders = sorted(path for path in answers_dir.glob("*") if path.is_dir())
    if not folders:
        raise RuntimeError(f"{answers_dir} has no answer file. Run `chispa update` first.")
    found, lines = {}, []
    for folder in folders:
        saved = read_answers(folder)
        rows = joined(saved, pool.read_after(pool_dir, int(folder.name)))
        found[int(folder.name)] = [
            {"year": int(folder.name)} | row
            for part in parts.PARTS
            for key in part.keys()
            for row in model_rows(part, key, rows, fitted[part.NAME])
        ]
        count = f"{len(saved)} answers with a row, {sum(late(one) for one in saved)} of them late"
        lines.append(f"{folder.name}: {count}, and {len(rows)} with a known outcome.")
    return found, lines


def run(answers_dir: Path, pool_dir: Path, results_dir: Path) -> str:
    """Make the table `scores_live` of each year with saved answers, and return the lines. A
    year with no known outcome has no table."""
    found, lines = tables(answers_dir, pool_dir)
    for year, table in found.items():
        write_tables({"scores_live": table}, year, results_dir)
    write_summary(results_dir)
    return "\n".join(lines)
