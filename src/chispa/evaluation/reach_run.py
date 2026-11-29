"""The run of the chance that a fire comes to an asset: the scores of each year, and the ranks.

The rows of each development year get values from the model of the other development years: a
cross-validation by year. The hypothesis says which questions get a rank: of the alerts with a
mapped fire, the model must put those that come to the group in a better sequence than the
distance alone. `docs/method.md` section 11.37 gives the rules.
"""

from pathlib import Path

import numpy as np

from chispa import config
from chispa.evaluation.confidence import full_auc
from chispa.evaluation.reach_chance import BASELINES, MODEL, year_values
from chispa.evaluation.reach_rows import arrival_table, reach_rows

Tables = dict[str, list[dict]]
# The AUC of all rows, and of the rows with a mapped fire and no answer before the moment.
AUCS = ("auc", "auc_with_fire")


def chance_tables(store_path: Path, raw_dir: Path) -> dict[int, Tables]:
    """Return the tables of each development year, and with the newest the table of the ranks."""
    development = [year for year in config.YEAR_ROLES if year < config.PART_TEST_YEAR]
    rows = {year: reach_rows(year, store_path, raw_dir) for year in development}
    scored = {}
    for year in development:
        training = [row for one in development if one != year for row in rows[one]]
        scored[year] = score_table(year_values(training, rows[year]))
    tables: dict[int, Tables] = {
        year: {"reach_chance": published(scored[year]), "reach_arrivals": arrival_table(rows[year])}
        for year in development
    }
    tables[max(development)]["reach_rank"] = rank_table(scored)
    return tables


def score_table(values: dict) -> list[dict]:
    """Return one row for each question and each model: the AUC of all rows, and the AUC of the
    rows with a mapped fire and no answer before the moment. The model is for those rows: it is
    the chance if the alert is a fire. Each AUC has its full precision: `published` rounds it."""
    table = []
    for (group, hours), found in values.items():
        yes, fire = found["yes"], found["fire"] & (found["hours"] >= 0)
        for model in (MODEL, *BASELINES):
            value = found["values"][model].astype(float)
            row = {"group": group, "hours": hours, "model": model, "rows": len(yes)}
            row |= {"yes": int(yes.sum()), "auc": full_auc(value, yes * 1.0)}
            row |= {"rows_with_fire": int(fire.sum()), "yes_with_fire": int(yes[fire].sum())}
            row["auc_with_fire"] = full_auc(value[fire], yes[fire] * 1.0)
            table.append(row)
    return table


def published(table: list[dict]) -> list[dict]:
    """Return the rows of a table of scores with each AUC rounded to 4 decimals."""
    return [row | {name: _round(row[name]) for name in AUCS} for row in table]


def rank_table(by_year: dict[int, list[dict]]) -> list[dict]:
    """Return, for each question, the mean AUC of the model and of each baseline in the years,
    and the hypothesis: a question with a rank has `hypothesis` true."""
    rows = [row for table in by_year.values() for row in table]
    table = []
    for group, hours in dict.fromkeys((row["group"], row["hours"]) for row in rows):
        of = {
            model: [
                r for r in rows if (r["group"], r["hours"], r["model"]) == (group, hours, model)
            ]
            for model in (MODEL, *BASELINES)
        }
        entry = {"group": group, "hours": hours, "yes": sum(row["yes"] for row in of[MODEL])}
        entry["yes_with_fire"] = sum(row["yes_with_fire"] for row in of[MODEL])
        for name in AUCS:
            entry |= {f"{name}_{model}": _round(_mean(found, name)) for model, found in of.items()}
        table.append(entry | hypothesis(of, entry["yes"]))
    return table


def hypothesis(of: dict[str, list[dict]], yes: int) -> dict:
    """Return the hypothesis for one question: of the rows with a mapped fire, the model has a
    higher mean AUC than the distance alone, and a higher AUC in `REACH_MIN_YEARS` years or more.
    A question with fewer than `REACH_MIN_YES` answers yes has no answer (None)."""
    pairs = zip(of[MODEL], of["distance"], strict=True)
    above = sum(
        a["auc_with_fire"] is not None
        and b["auc_with_fire"] is not None
        and a["auc_with_fire"] > b["auc_with_fire"]
        for a, b in pairs
    )
    model, distance = (_mean(of[name], "auc_with_fire") for name in (MODEL, "distance"))
    true = model is not None and distance is not None and model > distance
    true = true and above >= config.REACH_MIN_YEARS
    return {
        "years_above_distance": above,
        "hypothesis": true if yes >= config.REACH_MIN_YES else None,
    }


def _mean(rows: list[dict], name: str) -> float | None:
    found = [row[name] for row in rows if row[name] is not None]
    return float(np.mean(found)) if found else None


def _round(value: float | None) -> float | None:
    return None if value is None else round(float(value), 4)
