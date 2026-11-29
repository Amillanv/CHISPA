"""Tests of the one table of scores, with cases small enough for paper."""

import numpy as np

from chispa.evaluation import scores


def test_level_of_some_probabilities_against_one_constant():
    yes = np.array([1.0, 0.0, 0.0, 0.0])
    # The values expect 1.0 unit with the outcome, and 1 came. The constant 0.25 has a mean
    # square error of 0.1875, and the values one of (0.36 + 3 * 0.04) / 4 = 0.12.
    found = scores.level(np.array([0.4, 0.2, 0.2, 0.2]), yes, 0.25)
    assert (found["expected"], found["observed_to_expected"]) == (1.0, 1.0)
    assert found["brier_skill"] == round(1 - 0.12 / 0.1875, 4)
    assert scores.measures(np.array([0.4, 0.2, 0.2, 0.2]), yes) == {
        "rows": 4,
        "yes": 1,
        "base_rate": 0.25,
        "auc": 1.0,
    }


def year_row(year: int, expected: float, yes: int, skill: float, value: str = "percentage") -> dict:
    head = {"part": "confidence", "model": "30 minutes", "year": year, "role": scores.CROSS}
    counts = {"value": value, "rows": 100, "yes": yes, "base_rate": yes / 100, "auc": 0.8}
    level = {"expected": expected, "observed_to_expected": round(yes / expected, 4)}
    return head | counts | level | {"brier_skill": skill} | scores.TOGETHER


def test_percentage_needs_the_three_conditions_in_the_years_together(monkeypatch):
    monkeypatch.setattr("chispa.config.RISK_LEVEL_ALL", (0.8, 1.25))
    monkeypatch.setattr("chispa.config.RISK_LEVEL_YEAR", (0.5, 2.0))
    # Two years: 10 came for 10 expected, and 30 came for 20 expected. Together 40 for 30.
    table = [year_row(2019, 10.0, 10, 0.1), year_row(2020, 20.0, 30, 0.05)]
    found = scores.together(table)[0]
    assert (found["year"], found["rows"], found["yes"]) == ("2019 to 2020", 200, 40)
    assert (found["expected"], found["observed_to_expected"]) == (30.0, round(40 / 30, 4))
    assert (found["level_smallest_year"], found["level_largest_year"]) == (1.0, 1.5)
    # 1.3333 is not in the range of the years together: a rank.
    assert (found["brier_skill"], found["answer"]) == (0.05, "a rank")
    # With 24 for 20 in the second year: 34 for 30 is 1.1333, and each condition is true.
    table[1] = year_row(2020, 20.0, 24, 0.05)
    assert scores.together(table)[0]["answer"] == "a percentage"
    # One year with a Brier skill score that is not more than 0: a rank.
    table[0] = year_row(2019, 10.0, 10, -0.01)
    assert scores.together(table)[0]["answer"] == "a rank"
    # A value that is not a probability has an AUC and no level.
    other = year_row(2019, 10.0, 10, 0.1, "number of detections") | scores.NO_LEVEL
    found = scores.together([other])[0]
    assert (found["auc"], found["expected"], found["answer"]) == (0.8, None, None)


class Part:
    """A part whose fit keeps the years of its rows."""

    @staticmethod
    def fit(rows: list[dict]) -> dict:
        return {"years": sorted({row["year"] for row in rows})}


def test_a_year_of_the_fit_gets_the_model_of_the_other_years(monkeypatch):
    monkeypatch.setattr("chispa.config.POOL_FIT_YEARS", (2019, 2020, 2021))
    rows_of = {year: [{"year": year}] for year in (2019, 2020, 2021, 2022)}
    found = scores.fitted_of_years(Part, rows_of)
    assert found[2020] == {"years": [2019, 2021]}
    # A later year gets the model of each year of the fit.
    assert found[2022] == {"years": [2019, 2020, 2021]}


def test_percentage_of_a_year_reads_the_outcomes_of_the_year_before(monkeypatch):
    monkeypatch.setattr("chispa.config.RISK_RECALIBRATION_DELAY_DAYS", 1)
    monkeypatch.setattr("chispa.config.RISK_RECALIBRATION_WINDOW_DAYS", 1000)
    monkeypatch.setattr("chispa.config.RISK_RECALIBRATION_PRIOR", 1.0)
    day = 86_400.0
    # The year before: 4 alerts with the value 0.5, and one outcome. They expected 2.
    before = {"time": np.arange(4) * day, "value": np.full(4, 0.5)}
    before |= {"large": np.array([1.0, 0.0, 0.0, 0.0])}
    own = {"time": np.array([400 * day]), "value": np.array([0.5]), "large": np.array([0.0])}
    facts = {2019: {"past": before}, 2020: {"past": own}}
    # The factor is (1 + 1) / (2 + 1): the odds 1 become 2/3, and the percentage 0.4.
    assert np.isclose(scores.percentages(facts, 2020)[0], 0.4)
    # The first year has no year before it: its own alert is not known at its time.
    assert np.isclose(scores.percentages(facts, 2019)[0], 0.5)


def test_each_model_has_its_name_and_its_baselines():
    from chispa.parts import confidence, size

    assert scores.label("0") == "30 minutes"
    assert scores.label(("24", 1000.0)) == "24 hours, 1000 hectares"
    assert list(scores.baselines(confidence, "0")) == [
        "level of the fusion",
        "number of detections",
    ]
    # The advance of the newest step is a baseline only at the second moment.
    assert list(scores.baselines(size, ("0", 100.0))) == ["number of detections"]
    assert list(scores.baselines(size, ("24", 100.0))) == [
        "number of detections",
        "advance of the newest step",
    ]
