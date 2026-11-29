"""The scores of the chance that a fire comes to an asset, the model of each question, and the run.

The rows of each development year get values from models of the other development years: a
cross-validation by year. It compares the candidates, and it gives hypotheses 1 and 2 for the model
that the owner chose. The rows of each later year also get values from the models of the years
before it: `reach_level.py` makes the recalibration and the test from them.
`docs/method.md` section 11.37 gives the rules and the hypotheses.
"""

from pathlib import Path

import numpy as np

from chispa import config
from chispa.evaluation.confidence import full_auc, top_tenth
from chispa.evaluation.reach_chance import BASELINES, CANDIDATES, year_values
from chispa.evaluation.reach_level import level_tables
from chispa.evaluation.reach_rows import arrival_table, reach_rows

Tables = dict[str, list[dict]]
# The AUC of the rows of a table: each choice reads them with their full precision.
AUCS = ("auc", "auc_after_moment", "auc_with_fire")
# The test years: 2025 has an annual map, 2026 the Monitor map (section 11.37, the test).
TEST_YEARS = (config.PART_TEST_YEAR, config.RISK_TEST_YEAR)


def chance_tables(store_path: Path, raw_dir: Path, test_run: bool) -> dict[int, Tables]:
    """Return the tables of each development year, the choice and the level with the newest of
    them, and with a test run the tables of the test years.

    The test ran one time (section 11.37). A test run stops if its tables exist: they stay those of
    that run, and a second look is not a test.
    """
    done = [config.RESULTS_DIR / str(year) / "reach_test.csv" for year in TEST_YEARS]
    if test_run and any(path.exists() for path in done):
        raise SystemExit(
            "The test of the reach ran one time on 2026-11-28 (docs/method.md section 11.37). "
            "Its tables stay. Run `chispa reach-chance` with no --test-run."
        )
    development = [year for year in config.YEAR_ROLES if year < config.PART_TEST_YEAR]
    years = development + (list(TEST_YEARS) if test_run else [])
    rows = {year: reach_rows(year, store_path, raw_dir) for year in years}
    scored = {
        year: score_table(
            year_values(
                [row for one in development if one != year for row in rows[one]], rows[year]
            )
        )
        for year in development
    }
    choice = choice_table(scored)
    tables: dict[int, Tables] = {
        year: {"reach_chance": published(scored[year]), "reach_arrivals": arrival_table(rows[year])}
        for year in development
    }
    tables[max(development)]["reach_choice"] = choice
    # The values of a year from the models of the years before it: the form of the live use.
    # The trees need two training years: one of them chooses the number of trees.
    earlier = {
        year: year_values([row for one in years if one < year for row in rows[one]], rows[year])
        for year in years
        if sum(one < year for one in years) >= config.RISK_MIN_TRAINING_YEARS
    }
    for year in TEST_YEARS if test_run else ():
        tables[year] = {"reach_chance": published(score_table(earlier[year]))}
        tables[year]["reach_arrivals"] = arrival_table(rows[year])
    for year, found in level_tables(earlier, choice).items():
        tables[year] |= found
    return tables


def score_table(values: dict) -> list[dict]:
    """Return one row for each question and each model: the AUC and the top tenth, and for a
    candidate the Brier skill score and the large answers that came against those expected.

    The AUC after the moment leaves out the rows with an answer before the moment: their fire
    was at the group then. The AUC with a fire also leaves out the rows with no mapped fire: it
    says if the model knows which fires come to the group, and not only which alerts are fires.
    Each AUC has its full precision: `published` rounds it.
    """
    table = []
    for (group, hours), found in values.items():
        yes, after = found["yes"], found["hours"] >= 0
        fire = after & found["fire"]
        later = yes & (found["hours"] > config.REACH_LATER_H)
        for model in (*BASELINES, *CANDIDATES):
            value = found["values"][model].astype(float)
            top = top_tenth(value)
            row = {"group": group, "hours": hours, "model": model, "rows": len(yes)}
            row |= {"yes": int(yes.sum()), "auc": full_auc(value, yes * 1.0)}
            row |= {"top_tenth_yes": int(yes[top].sum()), "top_tenth_later": int(later[top].sum())}
            row |= {"yes_after_moment": int(yes[after].sum())}
            row["auc_after_moment"] = full_auc(value[after], yes[after] * 1.0)
            row |= {"rows_with_fire": int(fire.sum()), "yes_with_fire": int(yes[fire].sum())}
            row["auc_with_fire"] = full_auc(value[fire], yes[fire] * 1.0)
            # A baseline is a value for a sequence, not a chance: it has no level.
            level = {"brier_skill": None, "expected": None}
            if model in CANDIDATES:
                level = _level(value, yes, found["base_rate"])
            table.append(row | level)
    return table


def _level(chance: np.ndarray, yes: np.ndarray, base_rate: float) -> dict:
    """Return the Brier skill score against the share of the training rows, and the sum of the
    chances: the number of answers yes that the chances expect."""
    brier = float(((chance - yes) ** 2).mean()) if len(yes) else None
    constant = float(((base_rate - yes) ** 2).mean()) if len(yes) else None
    skill = 1 - brier / constant if brier is not None and constant else None
    return {"brier_skill": _round(skill), "expected": round(float(chance.sum()), 2)}


def _round(value: float | None) -> float | None:
    return None if value is None else round(float(value), 4)


def published(table: list[dict]) -> list[dict]:
    """Return the rows of a table of scores with each AUC rounded to 4 decimals."""
    return [row | {name: _round(row[name]) for name in AUCS} for row in table]


def choice_table(by_year: dict[int, list[dict]]) -> list[dict]:
    """Return, for each question, the mean AUC of each model, the model of the question, and
    hypotheses 1 and 2 for that model (section 11.37, rule 8)."""
    rows = [row | {"year": year} for year, table in by_year.items() for row in table]
    choices = []
    for group, hours in dict.fromkeys((row["group"], row["hours"]) for row in rows):
        of = {
            model: [
                r for r in rows if (r["group"], r["hours"], r["model"]) == (group, hours, model)
            ]
            for model in (*BASELINES, *CANDIDATES)
        }
        mean = {model: _mean(found, "auc") for model, found in of.items()}
        yes = sum(row["yes"] for row in of[CANDIDATES[0]])
        entry = {"group": group, "hours": hours, "yes": yes}
        entry |= {f"auc_{model}": _round(value) for model, value in mean.items()}
        for name in AUCS[1:]:
            entry |= {f"{name}_{model}": _round(_mean(found, name)) for model, found in of.items()}
        entry["chosen"] = config.REACH_MODEL if yes >= config.REACH_MIN_YES else None
        if entry["chosen"] is not None:
            entry |= _hypotheses(of, mean, entry["chosen"])
        choices.append(entry)
    # A question with no choice has no hypothesis: its row gets no value in those columns.
    names = list(dict.fromkeys(name for entry in choices for name in entry))
    return [{name: entry.get(name) for name in names} for entry in choices]


def _mean(rows: list[dict], name: str) -> float | None:
    found = [row[name] for row in rows if row[name] is not None]
    return float(np.mean(found)) if found else None


def _hypotheses(of: dict[str, list[dict]], mean: dict, chosen: str) -> dict:
    """Return hypotheses 1 and 2 for the model of a question."""
    found = {}
    for baseline in BASELINES:
        pairs = zip(of[chosen], of[baseline], strict=True)
        above = sum(
            a["auc"] is not None and b["auc"] is not None and a["auc"] > b["auc"] for a, b in pairs
        )
        found[f"years_above_{baseline}"] = above
    higher = all(
        mean[baseline] is not None and mean[chosen] > mean[baseline] for baseline in BASELINES
    )
    years = all(found[f"years_above_{b}"] >= config.REACH_MIN_YEARS for b in BASELINES)
    found["hypothesis_1"] = higher and years
    found["top_tenth_later_chosen"] = sum(row["top_tenth_later"] for row in of[chosen])
    found["top_tenth_later_growth_risk"] = sum(row["top_tenth_later"] for row in of["growth_risk"])
    return found
