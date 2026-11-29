"""The one table of scores: each part against the outcomes of the pool, with the same columns.

Each part of an alert (`parts/`) learns from the rows of 2019 to 2024 of the pool. This module
scores each part in the same way (`docs/method.md` section 7.4, rule 2). Each of those years
gets its values from a model that the other five years trained: a cross-validation by year.
The later years of the pool get the model of the six years: a comparison, because the parts
saw those alerts before. `chispa scores` makes the table `scores` of each year, and
`chispa fit` saves each part from the six years for the live answers.
"""

from functools import partial
from pathlib import Path

import numpy as np

from chispa import config
from chispa.evaluation import pool, pool_rows
from chispa.evaluation.report import separation, share, write_summary, write_tables
from chispa.parts import confidence, front_chance, size
from chispa.parts import fit as models

PARTS = (confidence, size, front_chance)
# The commands of the pool, with the text of their help.
COMMANDS = {
    "pool": "Make the rows that each model of an alert reads.",
    "fit": "Fit each part from the rows of the pool, and save it.",
    "scores": "Score each part against the outcomes of the pool.",
}
MOMENT_NAMES = {"0": "30 minutes", "24": "24 hours"}
CROSS, COMPARISON = "cross-validation by year", "comparison"
# The columns of the level of a value: only a value that is a probability has them.
NO_LEVEL = dict.fromkeys(("expected", "observed_to_expected", "brier_skill"))
# The columns that only the row of the years together has.
TOGETHER = dict.fromkeys(("level_smallest_year", "level_largest_year", "answer"))
DETECTIONS = {"number of detections": "detections_log"}
# The persistence rule: a fire with no measured advance in the newest step does not grow.
ADVANCE = {"advance of the newest step": "advance_m"}


def baselines(part: object, key: object) -> dict:
    """Return the baselines of one model of a part: the name of each value that the model must
    put in a better sequence, with the field of a row that has it. A baseline that is a model
    itself has, in the place of a field, the function that gives its values."""
    if part is confidence:
        return {"level of the fusion": "level"} | DETECTIONS
    if part is front_chance:
        return DETECTIONS | {"hour of the first detection": front_chance.hour_values}
    return DETECTIONS | (ADVANCE if key[0] == list(MOMENT_NAMES)[-1] else {})


def label(key: object) -> str:
    """Return the name of a model in the table: its moment and, if it has one, its limit."""
    if isinstance(key, str):
        return MOMENT_NAMES[key]
    return f"{MOMENT_NAMES[key[0]]}, {key[1]:g} hectares"


def read_pool(folder: Path) -> dict[int, list[dict]]:
    """Return the rows of each year of the pool: the years of the fit, then the later years."""
    years = (*config.POOL_FIT_YEARS, *config.POOL_COMPARE_YEARS)
    return {year: pool.read(folder, year) for year in years}


def fit_parts(folder: Path) -> list[str]:
    """Fit each part from the years of the fit, save it, and return one line for each part."""
    rows = [row for year in config.POOL_FIT_YEARS for row in pool.read(folder, year)]
    lines = []
    for part in PARTS:
        path = models.save(part.NAME, part.fit(rows), part.question())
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
    """Return how well some values put the units with the outcome first."""
    count = {"rows": len(yes), "yes": int(yes.sum()), "base_rate": share(yes.sum(), len(yes))}
    return count | {"auc": separation(values, yes)}


def level(chance: np.ndarray, yes: np.ndarray, constant: float) -> dict:
    """Return the level of some probabilities: the units with the outcome that they expected,
    those that came divided by that number, and the Brier skill score. The score is 1 minus the
    mean square error divided by that of one constant: the base rate of the training rows."""
    error = float(((constant - yes) ** 2).mean())
    skill = round(1 - float(((chance - yes) ** 2).mean()) / error, 4) if error else None
    expected = round(float(chance.sum()), 1)
    return {
        "expected": expected,
        "observed_to_expected": share(yes.sum(), chance.sum()),
        "brier_skill": skill,
    }


def facts_of(part: object, rows_of: dict[int, list[dict]], fitted: dict, key: object) -> dict:
    """Return, for each year, what the scores of one model of a part read: the rows of its
    question, their values and their outcomes. A part with a recalibration also has the alerts
    that can get a percentage: the factor of a later alert reads them."""
    facts = {}
    for year, rows in rows_of.items():
        asked = part.asked(rows, key)
        value, yes = part.values(fitted[year], asked, key), part.outcomes(asked, key)
        constant = fitted[year]["models"][part.name_of(key)]["base_rate"]
        facts[year] = {"rows": asked, "value": value, "yes": yes, "constant": constant}
        facts[year] |= {"fitted": fitted[year]}
        if part is confidence:
            keep = confidence.with_percentage(asked)
            time = np.array([row["at"] for row in asked])[keep]
            facts[year] |= {"keep": keep}
            facts[year] |= {"past": {"time": time, "value": value[keep], "large": yes[keep]}}
    return facts


def percentages(facts: dict[int, dict], year: int) -> np.ndarray:
    """Return the percentage of each alert of one year that can get one: its value with the
    factor of the outcomes that were known at its time. The known outcomes are those of the
    year and of the year before it, with the values that those alerts had."""
    older = [facts[one]["past"] for one in (year - 1, year) if one in facts]
    past = {name: np.concatenate([one[name] for one in older]) for name in older[0]}
    own = facts[year]["past"]
    return confidence.recalibrate(own["value"], confidence.factors(own["time"], past))


def model_rows(part: object, rows_of: dict[int, list[dict]], fitted: dict, key: object) -> list:
    """Return the rows of the table for one model of a part: for each year, the model, its
    percentage if the part has a recalibration, and each baseline."""
    facts, table = facts_of(part, rows_of, fitted, key), []
    for year, one in facts.items():
        role = CROSS if year in config.POOL_FIT_YEARS else COMPARISON
        head = {"part": part.NAME, "model": label(key), "year": year, "role": role}
        value, yes = one["value"], one["yes"]
        found = measures(value, yes) | level(value, yes, one["constant"])
        table.append(head | {"value": "model"} | found)
        if "past" in one:
            chance, kept = percentages(facts, year), yes[one["keep"]]
            found = measures(chance, kept) | level(chance, kept, one["constant"])
            table.append(head | {"value": "percentage"} | found)
        for name, field in baselines(part, key).items():
            if callable(field):
                other = field(one["fitted"], one["rows"])
            else:  # A row with no value of a baseline gets the lowest place.
                other = np.array([row[field] or 0.0 for row in one["rows"]], dtype=float)
            table.append(head | {"value": name} | measures(other, yes) | NO_LEVEL)
    return [row | TOGETHER for row in table]


def together(table: list[dict]) -> list[dict]:
    """Return one row for each model and value of a part: the years of the fit together.

    The AUC is the mean of the years. Observed to expected is that of all rows, with its
    smallest and its largest value of one year. The Brier skill score is the smallest of a year.
    A percentage has the answer of the three conditions of `docs/method.md` section 11.21.
    """
    found = []
    of_fit = [row for row in table if row["role"] == CROSS]
    for key in dict.fromkeys((row["part"], row["model"], row["value"]) for row in of_fit):
        rows = [row for row in of_fit if (row["part"], row["model"], row["value"]) == key]
        years = f"{rows[0]['year']} to {rows[-1]['year']}"
        one = {"part": key[0], "model": key[1], "year": years, "role": CROSS, "value": key[2]}
        one |= {"rows": sum(row["rows"] for row in rows), "yes": sum(row["yes"] for row in rows)}
        one |= {"base_rate": share(one["yes"], one["rows"])}
        one |= {"auc": round(float(np.mean([row["auc"] for row in rows])), 4)} | NO_LEVEL | TOGETHER
        if rows[0]["expected"] is not None:
            one |= _level_of_years(rows, one["yes"])
        found.append(one)
    return found


def _level_of_years(rows: list[dict], yes: int) -> dict:
    """Return the level columns of some years together, with the answer of the conditions."""
    levels = [row["observed_to_expected"] for row in rows]
    skill = min(row["brier_skill"] for row in rows)
    expected = sum(row["expected"] for row in rows)
    found = {"expected": round(expected, 1), "observed_to_expected": share(yes, expected)}
    found |= {"brier_skill": skill, "level_smallest_year": min(levels)}
    found |= {"level_largest_year": max(levels)}
    low, high = config.RISK_LEVEL_ALL
    in_year = config.RISK_LEVEL_YEAR[0] <= min(levels) and max(levels) <= config.RISK_LEVEL_YEAR[1]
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
    found = {year: {"scores": [row for row in table if row["year"] == year]} for year in rows_of}
    found[config.POOL_FIT_YEARS[-1]]["scores"] += together(table)
    return found


def run(command: str) -> str:
    """Do one command of the pool, and return its text: `pool` makes the rows, `fit` saves each
    part from the years of the fit, and `scores` makes the table of scores of each year."""
    if command == "pool":
        rows = partial(pool_rows.year_rows, store_path=config.STORE_PATH, raw_dir=config.RAW_DIR)
        return "\n".join(pool.write_years(rows, config.POOL_DIR))
    if command == "fit":
        return "\n".join(fit_parts(config.POOL_DIR))
    found = tables(read_pool(config.POOL_DIR))
    for year, of_year in found.items():
        write_tables(of_year, year, config.RESULTS_DIR)
    write_summary(config.RESULTS_DIR)
    return f"{min(found)} to {max(found)}: see results/SUMMARY.md, table scores."
