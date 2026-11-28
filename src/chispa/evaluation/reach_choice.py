"""The scores of the chance that a fire comes to an asset, the choice of a candidate, and the test.

The rows of each development year get values from models of the other development years: a
cross-validation by year. The rule of section 11.37 then chooses one candidate for each question.
The test year gets values from models of all development years, one time.
`docs/method.md` section 11.37 gives the rules and the hypotheses.
"""

from pathlib import Path

import numpy as np

from chispa import config
from chispa.evaluation.confidence import separation, top_tenth
from chispa.evaluation.reach_chance import BASELINES, CANDIDATES, year_values
from chispa.evaluation.reach_rows import arrival_table, reach_rows

Tables = dict[str, list[dict]]
LATER_H = (
    24  # Hypothesis 2 counts the answers that came this number of hours or more after the moment.
)


def chance_tables(store_path: Path, raw_dir: Path, test_run: bool) -> dict[int, Tables]:
    """Return the tables of each development year, the choice with the newest of them, and with a
    test run the tables of the test year."""
    development = [year for year in config.YEAR_ROLES if year < config.PART_TEST_YEAR]
    rows = {year: reach_rows(year, store_path, raw_dir) for year in development}
    tables = {}
    for year in development:
        training = [row for other in development if other != year for row in rows[other]]
        scored = score_table(year_values(training, rows[year]))
        tables[year] = {"reach_chance": scored, "reach_arrivals": arrival_table(rows[year])}
    choice = choice_table({year: tables[year]["reach_chance"] for year in development})
    tables[max(development)]["reach_choice"] = choice
    if test_run:
        tested = reach_rows(config.PART_TEST_YEAR, store_path, raw_dir)
        every = [row for year in development for row in rows[year]]
        scored = score_table(year_values(every, tested))
        tables[config.PART_TEST_YEAR] = {
            "reach_chance": scored,
            "reach_arrivals": arrival_table(tested),
            "reach_test": test_table(choice, scored),
        }
    return tables


def score_table(values: dict) -> list[dict]:
    """Return one row for each question and each model: the AUC and the top tenth, and for a
    candidate the Brier skill score and the large answers that came against those expected."""
    table = []
    for (group, hours), found in values.items():
        yes = found["yes"]
        later = yes & (found["hours"] >= LATER_H)
        for model in (*BASELINES, *CANDIDATES):
            value = found["values"][model].astype(float)
            top = top_tenth(value)
            row = {"group": group, "hours": hours, "model": model, "rows": len(yes)}
            row |= {"yes": int(yes.sum()), "auc": _round(separation(value, yes * 1.0))}
            row |= {"top_tenth_yes": int(yes[top].sum()), "top_tenth_later": int(later[top].sum())}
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


def choice_table(by_year: dict[int, list[dict]]) -> list[dict]:
    """Return, for each question, the mean AUC of each model, the chosen candidate, hypotheses 1
    and 2, and if the chosen candidate can give a percentage (section 11.37, rules 8 and 10)."""
    rows = [row | {"year": year} for year, table in by_year.items() for row in table]
    choices = []
    for group, hours in dict.fromkeys((row["group"], row["hours"]) for row in rows):
        of = {
            model: [
                r for r in rows if (r["group"], r["hours"], r["model"]) == (group, hours, model)
            ]
            for model in (*BASELINES, *CANDIDATES)
        }
        mean = {model: _mean_auc(found) for model, found in of.items()}
        yes = sum(row["yes"] for row in of[CANDIDATES[0]])
        entry = {"group": group, "hours": hours, "yes": yes}
        entry |= {f"auc_{model}": value for model, value in mean.items()}
        entry["chosen"] = _chosen(mean) if yes >= config.REACH_MIN_YES else None
        if entry["chosen"] is not None:
            entry |= _hypotheses(of, mean, entry["chosen"])
        choices.append(entry)
    # A question with no choice has no hypothesis: its row gets no value in those columns.
    names = list(dict.fromkeys(name for entry in choices for name in entry))
    return [{name: entry.get(name) for name in names} for entry in choices]


def _mean_auc(rows: list[dict]) -> float | None:
    found = [row["auc"] for row in rows if row["auc"] is not None]
    return round(float(np.mean(found)), 4) if found else None


def _chosen(mean: dict[str, float | None]) -> str | None:
    """Return the candidate with the highest mean AUC, or a simpler one that is near it (rule 8)."""
    scored = {model: mean[model] for model in CANDIDATES if mean[model] is not None}
    if not scored:
        return None
    best = max(scored.values())
    return next(
        m for m in CANDIDATES if m in scored and scored[m] >= best - config.REACH_SIMPLER_MARGIN
    )


def _hypotheses(of: dict[str, list[dict]], mean: dict, chosen: str) -> dict:
    """Return hypotheses 1 and 2 for the chosen candidate, and the conditions of a percentage."""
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
    return found | {"percentage": _percentage(of[chosen])}


def _percentage(rows: list[dict]) -> bool:
    """Return True if the chances can be a percentage: the three conditions of section 11.21."""
    skill = all(row["brier_skill"] is not None and row["brier_skill"] > 0 for row in rows)
    level = [row["yes"] / row["expected"] if row["expected"] else None for row in rows]
    low, high = config.RISK_LEVEL_YEAR
    each = all(found is not None and low <= found <= high for found in level)
    expected = sum(row["expected"] for row in rows)
    low, high = config.RISK_LEVEL_ALL
    every = expected > 0 and low <= sum(row["yes"] for row in rows) / expected <= high
    return bool(skill and each and every)


def test_table(choice: list[dict], scored: list[dict]) -> list[dict]:
    """Return hypothesis 3 for each question with a chosen candidate: in the test year, the chosen
    candidate has a higher AUC than each baseline. With too few answers yes it has no answer."""
    auc = {(row["group"], row["hours"], row["model"]): row for row in scored}
    table = []
    for entry in choice:
        if entry["chosen"] is None:
            continue
        key = (entry["group"], entry["hours"])
        row = {"group": key[0], "hours": key[1], "chosen": entry["chosen"]}
        row["yes"] = auc[(*key, entry["chosen"])]["yes"]
        row |= {f"auc_{m}": auc[(*key, m)]["auc"] for m in BASELINES}
        chosen = row["auc_chosen"] = auc[(*key, entry["chosen"])]["auc"]
        enough = row["yes"] >= config.RISK_TEST_MIN_LARGE  # The minimum of the growth risk test.
        above = all(
            chosen is not None and row[f"auc_{m}"] is not None and chosen > row[f"auc_{m}"]
            for m in BASELINES
        )
        row["hypothesis_3"] = above if enough else None
        table.append(row)
    return table
