"""The one table of scores: each part against the outcomes of the pool, with the same columns.

Each part of an alert (`parts/`) learns from the rows of 2019 to 2024 of the pool. This module
scores each part in the same way (`docs/method.md` section 7.4, rule 2). Each of those years
gets its values from a model that the other five years trained: a cross-validation by year.
The later years of the pool get the model of the six years: a comparison, because the parts
saw those alerts before. `chispa scores` makes the table `scores` of each year, and
`chispa fit` saves each part from the six years for the live answers.
"""

import csv
from functools import partial
from pathlib import Path

import numpy as np

from chispa import config, pool
from chispa.evaluation import pool_rows
from chispa.evaluation.report import full_auc, share, write_summary, write_tables
from chispa.parts import confidence, front_chance, reach, size
from chispa.parts import fit as models

PARTS = (confidence, size, front_chance, reach)
# The commands of the pool, with the text of their help.
COMMANDS = {
    "pool": "Make the rows that each model of an alert reads.",
    "fit": "Fit each part from the rows of the pool, and save it.",
    "scores": "Score each part against the outcomes of the pool.",
}
CROSS, COMPARISON = "cross-validation by year", "comparison"
ALL = "cross-validation by year, the years together"
# The columns of the level of a value: only a value that is a probability has them.
NO_LEVEL = dict.fromkeys(("expected", "observed_to_expected", "brier_skill"))
# The columns that only the row of the years together has.
TOGETHER = dict.fromkeys(("level_smallest_year", "level_largest_year", "answer"))
# The rows of a question of the reach with the answer yes before the moment: the model learns
# from them, and they are not scored. Only the rows of the model of the reach have this column.
BEFORE = {"yes_before_moment": None}
DETECTIONS = {"number of detections": "detections_log"}
# The persistence rule: a fire with no measured advance in the newest step does not grow.
ADVANCE = {"advance of the newest step": "advance_m"}
DISTANCE = "distance to the zone"
# The two values of the confidence after its recalibration: for the alerts that are not on a
# known fire by the map, and for the alerts that a live alert can be (`confidence.asked_live`).
PERCENTAGE, LIVE = "percentage", "percentage, mark of the detections"


def baselines(part: object, key: object) -> dict:
    """Return the baselines of one model of a part: the name of each value that the model must
    put in a better sequence, with the field of a row that has it. A baseline that is not a
    field has, in the place of a field, the function that gives its values."""
    if part is confidence:
        return {"level of the fusion": "level"} | DETECTIONS
    if part is front_chance:
        return DETECTIONS | {"hour of the first detection": front_chance.hour_values}
    if part is reach:
        return {DISTANCE: lambda fitted, rows: reach.distance_values(key[0], rows)}
    return DETECTIONS | (ADVANCE if key[0] == list(models.MOMENT_NAMES)[-1] else {})


def baseline_values(field: object, fitted: dict, rows: list[dict]) -> np.ndarray:
    """Return the values of one baseline for some rows: a field of each row, or what its
    function gives. A row with no value of a field gets the lowest place."""
    if callable(field):
        return field(fitted, rows)
    return np.array([row[field] or 0.0 for row in rows], dtype=float)


def read_pool(folder: Path) -> dict[int, list[dict]]:
    """Return the rows of each year of the pool: the years of the fit, then the later years."""
    years = (*config.POOL_FIT_YEARS, *config.POOL_COMPARE_YEARS)
    return {year: pool.read(folder, year) for year in years}


def answer_kinds(part: object, table: list[dict]) -> dict[str, str]:
    """Return the kind of the answer of each model of a part, from the rows of the table for
    the years of the fit together: a percentage, a rank, or why a question has no rank. The
    confidence has the kind of the value that a live alert gets."""
    value = LIVE if part is confidence else "model"
    of_label = {
        row["model"]: row["answer"]
        for row in table
        if (row["part"], row["role"], row["value"]) == (part.NAME, ALL, value)
    }
    return {part.name_of(key): of_label[part.label(key)] for key in part.keys()}


def fit_parts(folder: Path, results_dir: Path) -> list[str]:
    """Fit each part from the years of the fit, save it, and return one line for each part.

    A saved part has the kind of the answer of each of its models. It comes from the table
    `scores` of the last year of the fit, thus `chispa scores` runs first.
    """
    path = results_dir / str(config.POOL_FIT_YEARS[-1]) / "scores.csv"
    if not path.exists():
        raise RuntimeError("Run `chispa scores` first: the kind of each answer is in its table.")
    with path.open(newline="") as file:
        table = list(csv.DictReader(file))
    rows = [row for year in config.POOL_FIT_YEARS for row in pool.read(folder, year)]
    lines = []
    for part in PARTS:
        fitted = part.fit(rows) | {"answers": answer_kinds(part, table)}
        binary = getattr(part, "TREES", False)
        path = models.save(part.NAME, fitted, part.question(), binary)
        years = f"{config.POOL_FIT_YEARS[0]} to {config.POOL_FIT_YEARS[-1]}"
        lines.append(f"{part.NAME}: the model of {years} is in {path}.")
    return lines


def fitted_of_years(part: object, rows_of: dict[int, list[dict]]) -> dict[int, dict]:
    """Return the fitted part that scores each year. For a year of the fit: the part from the
    other years of the fit. For a later year: the part from each year of the fit."""
    fit_years = config.POOL_FIT_YEARS
    final = part.fit([row for year in fit_years for row in rows_of[year]])
    found = {year: final for year in rows_of if year not in fit_years}
    for year in fit_years:
        others = [row for other in fit_years if other != year for row in rows_of[other]]
        found[year] = part.fit(others)
    return found


def measures(values: np.ndarray, yes: np.ndarray) -> dict:
    """Return how well some values put the units with the outcome first. The AUC has its full
    precision: a decision between two values reads it, and `tables` rounds it."""
    count = {"rows": len(yes), "yes": int(yes.sum()), "base_rate": share(yes.sum(), len(yes))}
    return count | {"auc": full_auc(values, yes)}


def level(chance: np.ndarray, yes: np.ndarray, constant: float | None) -> dict:
    """Return the level of some probabilities: the units with the outcome that they expected,
    those that came divided by that number, and the Brier skill score. The score is 1 minus the
    mean square error divided by that of one constant: the base rate of the training rows.
    With no constant, the score is absent."""
    error = 0.0 if constant is None else float(((constant - yes) ** 2).mean())
    skill = round(1 - float(((chance - yes) ** 2).mean()) / error, 4) if error else None
    expected = round(float(chance.sum()), 1)
    return {
        "expected": expected,
        "observed_to_expected": share(yes.sum(), chance.sum()),
        "brier_skill": skill,
    }


def facts_of(part: object, rows_of: dict[int, list[dict]], fitted: dict, key: object) -> dict:
    """Return, for each year, what the scores of one model of a part read: the rows of its
    question, their values and their outcomes. The confidence also has the alerts that can get
    a percentage, with the mark of the map and with the mark of the detections."""
    facts = {}
    for year, rows in rows_of.items():
        asked = part.asked(rows, key)
        value, yes = part.values(fitted[year], asked, key), part.outcomes(asked, key)
        constant = fitted[year]["models"][part.name_of(key)]["base_rate"]
        facts[year] = {"rows": asked, "value": value, "yes": yes, "constant": constant}
        facts[year] |= {"fitted": fitted[year]}
        if part is confidence:
            live = confidence.asked_live(rows, key)
            facts[year][PERCENTAGE] = with_percentage(asked, value, yes)
            found = confidence.values(fitted[year], live, key)
            facts[year][LIVE] = with_percentage(live, found, confidence.outcomes(live, key))
    return facts


def with_percentage(rows: list[dict], value: np.ndarray, yes: np.ndarray) -> dict:
    """Return the time, the value and the outcome of the alerts of some rows that can get a
    percentage: the factor of a later alert reads them."""
    keep = confidence.with_percentage(rows)
    time = np.array([row["at"] for row in rows], dtype=float)[keep]
    return {"time": time, "value": value[keep], "large": yes[keep]}


def percentages(facts: dict[int, dict], year: int, group: str) -> np.ndarray:
    """Return the percentage of each alert of one year that can get one: its value with the
    factor of the outcomes that were known at its time. The known outcomes are those of the
    year and of the year before it, for the alerts of the same group, with the values that
    those alerts had."""
    older = [facts[one][group] for one in (year - 1, year) if one in facts]
    past = {name: np.concatenate([one[name] for one in older]) for name in older[0]}
    own = facts[year][group]
    return confidence.recalibrate(own["value"], confidence.factors(own["time"], past))


def model_rows(part: object, rows_of: dict[int, list[dict]], fitted: dict, key: object) -> list:
    """Return the rows of the table for one model of a part: for each year, the model, its
    percentage if the part has a recalibration, and each baseline."""
    facts, table = facts_of(part, rows_of, fitted, key), []
    for year, one in facts.items():
        role = CROSS if year in config.POOL_FIT_YEARS else COMPARISON
        head = {"part": part.NAME, "model": part.label(key), "year": year, "role": role}
        value, yes = one["value"], one["yes"]
        found = measures(value, yes) | level(value, yes, one["constant"])
        if part is reach:
            found |= {"yes_before_moment": reach.yes_before(rows_of[year], key)}
        table.append(head | {"value": "model"} | found)
        for group in (PERCENTAGE, LIVE) if PERCENTAGE in one else ():
            chance, kept = percentages(facts, year, group), one[group]["large"]
            found = measures(chance, kept) | level(chance, kept, one["constant"])
            table.append(head | {"value": group} | found)
        for name, field in baselines(part, key).items():
            other = baseline_values(field, one["fitted"], one["rows"])
            table.append(head | {"value": name} | measures(other, yes) | NO_LEVEL)
    return [BEFORE | row | TOGETHER for row in table]


def together(table: list[dict]) -> list[dict]:
    """Return one row for each model and value of a part: the years of the fit together.

    The AUC is the mean of the years. Observed to expected is that of all rows, with its
    smallest and its largest value of one year. The Brier skill score is the smallest of a year.
    A probability has the answer of the three conditions of `docs/method.md` section 11.21.
    A model of the reach has the answer of its own rule (`rank_against_distance`).
    """
    found = []
    of_fit = [row for row in table if row["role"] == CROSS]
    for key in dict.fromkeys((row["part"], row["model"], row["value"]) for row in of_fit):
        rows = [row for row in of_fit if (row["part"], row["model"], row["value"]) == key]
        years = f"{rows[0]['year']} to {rows[-1]['year']}"
        one = {"part": key[0], "model": key[1], "year": years, "role": ALL, "value": key[2]}
        one |= {"rows": sum(row["rows"] for row in rows), "yes": sum(row["yes"] for row in rows)}
        one |= {"base_rate": share(one["yes"], one["rows"]), "auc": _mean_auc(rows)}
        one |= NO_LEVEL | BEFORE | TOGETHER
        if rows[0]["expected"] is not None:
            one |= _level_of_years(rows, one["yes"])
        if key[0] == reach.NAME and key[2] == "model":
            one["yes_before_moment"] = sum(row["yes_before_moment"] for row in rows)
            one["answer"] = rank_against_distance(of_fit, one)
        found.append(one)
    return found


def _mean_auc(rows: list[dict]) -> float | None:
    """Return the mean AUC of the years that have one: a year with one answer only has none."""
    found = [row["auc"] for row in rows if row["auc"] is not None]
    return float(np.mean(found)) if found else None


def rank_against_distance(of_fit: list[dict], one: dict) -> str:
    """Return the answer of one question of the reach (`docs/method.md` section 11.37): a rank
    only with enough answers yes, and only if the model puts the fires that come to the group
    in a better sequence than the distance alone, in the mean and in enough years."""
    # The rows with the answer yes of a question: those before the moment also (section 11.37).
    if one["yes"] + one["yes_before_moment"] < config.REACH_MIN_YES:
        return f"no rank: fewer than {config.REACH_MIN_YES} answers yes"
    of = {
        value: [row for row in of_fit if (row["model"], row["value"]) == (one["model"], value)]
        for value in ("model", DISTANCE)
    }
    above = sum(
        a["auc"] is not None and b["auc"] is not None and a["auc"] > b["auc"]
        for a, b in zip(of["model"], of[DISTANCE], strict=True)
    )
    better = _mean_auc(of["model"]) > _mean_auc(of[DISTANCE])
    if better and above >= config.REACH_MIN_YEARS:
        return "a rank"
    return "no rank: the distance alone does as well"


def _level_of_years(rows: list[dict], yes: int) -> dict:
    """Return the level columns of some years together, with the answer of the conditions."""
    levels = [row["observed_to_expected"] for row in rows]
    skill = min(row["brier_skill"] for row in rows)
    expected = sum(row["expected"] for row in rows)
    found = {"expected": round(expected, 1), "observed_to_expected": share(yes, expected)}
    found |= {"brier_skill": skill, "level_smallest_year": min(levels)}
    found |= {"level_largest_year": max(levels)}
    low, high = config.PERCENTAGE_LEVEL_ALL
    in_year = (
        config.PERCENTAGE_LEVEL_YEAR[0] <= min(levels)
        and max(levels) <= config.PERCENTAGE_LEVEL_YEAR[1]
    )
    holds = skill > 0 and low <= found["observed_to_expected"] <= high and in_year
    return found | {"answer": "a percentage" if holds else "a rank"}


def tables(rows_of: dict[int, list[dict]]) -> dict[int, dict[str, list[dict]]]:
    """Return the table `scores` of each year of the pool. The table of the last year of the
    fit also has the rows of the years of the fit together."""
    table = []
    for part in PARTS:
        fitted = fitted_of_years(part, rows_of)
        for key in part.keys():
            table += model_rows(part, rows_of, fitted, key)
    table += together(table)
    for row in table:
        row["auc"] = None if row["auc"] is None else round(row["auc"], 4)
    found = {year: {"scores": [row for row in table if row["year"] == year]} for year in rows_of}
    # The rows of the years together have the years as text: they go to the last year of the fit.
    found[config.POOL_FIT_YEARS[-1]]["scores"] += [row for row in table if row["role"] == ALL]
    return found


def run(command: str) -> str:
    """Do one command of the pool, and return its text: `pool` makes the rows, `fit` saves each
    part from the years of the fit, and `scores` makes the table of scores of each year."""
    if command == "pool":
        rows = partial(pool_rows.year_rows, store_path=config.STORE_PATH, raw_dir=config.RAW_DIR)
        return "\n".join(pool.write_years(rows, config.POOL_DIR))
    if command == "fit":
        return "\n".join(fit_parts(config.POOL_DIR, config.RESULTS_DIR))
    found = tables(read_pool(config.POOL_DIR))
    for year, of_year in found.items():
        write_tables(of_year, year, config.RESULTS_DIR)
    write_summary(config.RESULTS_DIR)
    return f"{min(found)} to {max(found)}: see results/SUMMARY.md, table scores."
