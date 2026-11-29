"""The level of the chance that a fire comes to an asset: the recalibration, and the test.

The share of the alerts whose fire comes to an asset changes with the year, as the share of the
large fires does. The recalibration of the growth risk (section 11.24) corrects the level with the
outcomes that are known at the time of an alert. The values here come from the models of the
years before the year of an alert: the form of the live use. `docs/method.md` section 11.37.
"""

import numpy as np

from chispa import config
from chispa.evaluation.confidence import full_auc
from chispa.evaluation.reach_chance import BASELINES
from chispa.risk import factors, recalibrate

Tables = dict[str, list[dict]]
Earlier = dict[int, dict]  # For each year, the values of each question from the years before it.


def level_tables(earlier: Earlier, choice: list[dict]) -> dict[int, Tables]:
    """Return the level of each year, the conditions of a percentage with the newest development
    year, and the test of each test year.

    `earlier` has the years with two training years or more. The known outcomes of the first of
    them are of that year only: the year before it has no values. A question gets a chance only
    with a model and hypothesis 1 true.
    """
    questions = [
        (entry["group"], entry["hours"])
        for entry in choice
        if entry["chosen"] and entry["hypothesis_1"]
    ]
    tables: dict[int, Tables] = {}
    for year in earlier:
        value, factor = recalibrated(earlier, year)
        level = [
            {"group": q[0], "hours": q[1]} | level_row(earlier[year][q], value[q], factor[q])
            for q in questions
        ]
        tables[year] = {"reach_level": level}
    development = [year for year in tables if year < config.PART_TEST_YEAR]
    percentage = percentage_table({year: tables[year]["reach_level"] for year in development})
    tables[max(development)]["reach_percentage"] = percentage
    for year in tables:
        if year >= config.PART_TEST_YEAR:
            tables[year]["reach_test"] = test_table(
                earlier[year], tables[year]["reach_level"], percentage
            )
    # Each decision above read the values with their full precision. The tables have them rounded.
    return {
        year: {name: [published(row) for row in rows] for name, rows in of_year.items()}
        for year, of_year in tables.items()
    }


def published(row: dict) -> dict:
    """Return a row with the expected answers rounded to 2 decimals and each other number to 4."""
    return {
        name: round(value, 2 if name == "expected" else 4) if isinstance(value, float) else value
        for name, value in row.items()
    }


def recalibrated(earlier: Earlier, year: int) -> tuple[dict, dict]:
    """Return the values of the model after the recalibration, and the factor, for each question
    of one year.

    The known outcomes are those of the year and of the year before it, with the values that
    those alerts had at their time (section 11.24). A chance for more hours is not smaller.
    """
    value, factor = {}, {}
    for question, found in earlier[year].items():
        older = [earlier[one][question] for one in (year - 1, year) if one in earlier]
        past = {
            "time": np.concatenate([one["at"] for one in older]),
            "value": np.concatenate([one["values"][config.REACH_MODEL] for one in older]),
            "large": np.concatenate([one["yes"] * 1.0 for one in older]),
        }
        factor[question] = factors(found["at"], past)
        value[question] = recalibrate(found["values"][config.REACH_MODEL], factor[question])
    for group in config.REACH_GROUPS:
        larger = np.zeros(0)
        for hours in config.REACH_HOURS:
            now = value[(group, hours)]
            larger = value[(group, hours)] = np.maximum(larger, now) if larger.size else now
    return value, factor


def level_row(found: dict, value: np.ndarray, factor: np.ndarray) -> dict:
    """Return the level of the model for one question and one year, after and before the
    recalibration: the answers yes that came against those expected, the Brier skill score
    against the share of the training rows, and the AUC."""
    yes, before = found["yes"] * 1.0, found["values"][config.REACH_MODEL]
    constant = float(((found["base_rate"] - yes) ** 2).mean()) if len(yes) else 0.0
    return {
        "rows": len(yes),
        "yes": int(yes.sum()),
        "expected": float(value.sum()),
        "observed_to_expected": _ratio(yes.sum(), value.sum()),
        "observed_to_expected_before": _ratio(yes.sum(), before.sum()),
        "brier_skill": _skill(value, yes, constant),
        "brier_skill_before": _skill(before, yes, constant),
        "auc": full_auc(value, yes),
        "auc_before": full_auc(before, yes),
        "factor_median": float(np.median(factor)) if len(factor) else None,
    }


def _skill(value: np.ndarray, yes: np.ndarray, constant: float) -> float | None:
    return 1 - float(((value - yes) ** 2).mean()) / constant if constant else None


def _ratio(part: float, total: float) -> float | None:
    return float(part) / float(total) if total else None


def percentage_table(by_year: dict[int, list[dict]]) -> list[dict]:
    """Return, for each question, the three conditions of a percentage in the scored years
    (section 11.21): a Brier skill score of more than 0 in each year, the level of each year
    in its range, and the level of all years in its range."""
    rows = [row for table in by_year.values() for row in table]
    low, high = config.RISK_LEVEL_YEAR
    all_low, all_high = config.RISK_LEVEL_ALL
    table = []
    for question in dict.fromkeys((row["group"], row["hours"]) for row in rows):
        of = [row for row in rows if (row["group"], row["hours"]) == question]
        level = [row["observed_to_expected"] for row in of]
        skill = [row["brier_skill"] for row in of]
        yes, expected = sum(row["yes"] for row in of), sum(row["expected"] for row in of)
        every = _ratio(yes, expected)
        conditions = (
            all(found is not None and found > 0 for found in skill),
            all(found is not None and low <= found <= high for found in level),
            every is not None and all_low <= every <= all_high,
        )
        known = [found for found in level if found is not None]
        table.append(
            {"group": question[0], "hours": question[1], "years": len(of), "yes": yes}
            | {"expected": expected, "observed_to_expected": every}
            | {
                "level_smallest": min(known, default=None),
                "level_largest": max(known, default=None),
            }
            | {"brier_skill_smallest": min((s for s in skill if s is not None), default=None)}
            | {"percentage": all(conditions)}
        )
    return table


def test_table(found: dict, level: list[dict], percentage: list[dict]) -> list[dict]:
    """Return hypotheses 3 and 4 for each question with a chance, in one test year.

    Hypothesis 3: the model has a higher AUC than each baseline, with its values before the
    recalibration. Hypothesis 4: for a question with a percentage in the development years, the
    percentage holds (section 11.25). With too few answers yes, a hypothesis has no answer.
    """
    passed = {(row["group"], row["hours"]): row["percentage"] for row in percentage}
    low, high = config.RISK_LEVEL_YEAR
    table = []
    for row in level:
        question = (row["group"], row["hours"])
        yes, values = found[question]["yes"] * 1.0, found[question]["values"]
        # The decision reads each AUC with its full precision, and the table has it rounded.
        auc = {name: full_auc(values[name], yes) for name in (config.REACH_MODEL, *BASELINES)}
        model = auc[config.REACH_MODEL]
        above = model is not None and all(auc[b] is not None and model > auc[b] for b in BASELINES)
        level_ok = (
            row["observed_to_expected"] is not None and low <= row["observed_to_expected"] <= high
        )
        holds = row["brier_skill"] is not None and row["brier_skill"] > 0 and level_ok
        enough = row["yes"] >= config.RISK_TEST_MIN_LARGE  # The minimum of the growth risk test.
        table.append(
            {"group": question[0], "hours": question[1], "rows": row["rows"], "yes": row["yes"]}
            | {f"auc_{name}": value for name, value in auc.items()}
            | {"hypothesis_3": above if enough else None}
            | {"percentage_in_development": passed[question]}
            | {name: row[name] for name in ("expected", "observed_to_expected", "brier_skill")}
            | {"hypothesis_4": holds if enough and passed[question] else None}
        )
    return table
