"""Tests of the chance that a fire comes to an asset if the alert is a fire: the model, its
scores and the hypothesis, with cases small enough for paper.

The rows of the tests of the model are synthetic: they test a rule of the values, and give no
result.
"""

import numpy as np

from chispa import config
from chispa.evaluation import reach_chance, reach_run
from chispa.evaluation.reach_rows import FIRST
from chispa.evaluation.risk import model_names

GROUPS = tuple(config.REACH_GROUPS)
NAMES = set(model_names(FIRST)).union(*(reach_chance.place_names(group) for group in GROUPS))


def _row(year: int, value: float, fire: bool, hours: float, at_group: bool = False) -> dict:
    return {
        "inputs": dict.fromkeys(NAMES, value),
        "km": dict.fromkeys(GROUPS, 1.0 + value),
        "at_group": dict.fromkeys(GROUPS, at_group),
        "hours": dict.fromkeys(GROUPS, hours),
        "size_ha": 50.0 if fire else 0.0,
        "matched": fire,
        "year": year,
    }


def test_the_model_learns_only_from_the_rows_with_a_mapped_fire():
    # Each training row with a fire came to the group in 5 hours, and each row with no fire never.
    # The model learns from the rows with a fire only: it has one answer, and gives it to each row.
    learn = [_row(2019 + i % 3, float(i), True, 5.0) for i in range(10)]
    learn += [_row(2019 + i % 3, float(i), False, np.inf) for i in range(10)]
    rows = [_row(2023, 3.0, False, np.inf), _row(2023, 7.0, True, 5.0)]
    found = reach_chance.group_values("buildings", learn, rows, np.array([0.1, 0.2]))
    assert found[("buildings", 12)]["values"][reach_chance.MODEL].tolist() == [1.0, 1.0]
    assert found[("buildings", 12)]["fire"].tolist() == [False, True]


def test_a_chance_for_more_hours_is_not_smaller_and_a_row_at_the_group_is_left_out(monkeypatch):
    monkeypatch.setattr(config, "FORECAST_MAX_TREES", 10)
    monkeypatch.setattr(config, "FORECAST_LEAVES", (4,))
    random = np.random.default_rng(0)

    def row(year: int) -> dict:
        hours = float(random.choice([5.0, 20.0, 60.0, 150.0, np.inf]))
        found = _row(year, 0.0, bool(random.random() < 0.6), hours, random.random() < 0.2)
        found["inputs"] = {name: float(random.normal()) for name in NAMES}
        return found

    training = [row(2019 + i % 3) for i in range(300)]
    scored = [row(2023) for _ in range(40)]
    values = reach_chance.year_values(training, scored)
    away = sum(not row["at_group"]["buildings"] for row in scored)
    assert len(values[("buildings", 12)]["yes"]) == away < 40
    chances = [values[("buildings", h)]["values"][reach_chance.MODEL] for h in config.REACH_HOURS]
    assert all((more >= fewer).all() for fewer, more in zip(chances, chances[1:], strict=False))


def test_a_year_with_each_alert_at_the_group_has_no_row_and_no_error(monkeypatch):
    monkeypatch.setattr(config, "FORECAST_MAX_TREES", 5)
    monkeypatch.setattr(config, "FORECAST_LEAVES", (4,))
    monkeypatch.setattr(config, "REACH_GROUPS", {"buildings": ("buildings_1",)})
    training = [
        _row(2019 + i % 3, float(i % 7), i % 2 == 1, 5.0 if i % 3 else np.inf) for i in range(60)
    ]
    values = reach_chance.year_values(training, [_row(2023, 1.0, True, 5.0, True)] * 5)
    assert len(values[("buildings", 12)]["values"][reach_chance.MODEL]) == 0


def test_the_auc_with_a_fire_leaves_out_the_alerts_with_no_fire_and_a_fire_that_was_there():
    # Row 1 came before the moment. Row 4 has no mapped fire. Rows 2 and 3 are left: one yes.
    hours = np.array([-2.0, 10.0, np.inf, np.inf])
    found = {"hours": hours, "yes": hours <= 12, "fire": np.array([True, True, True, False])}
    found["values"] = dict.fromkeys(
        (reach_chance.MODEL, *reach_chance.BASELINES), np.array([0.9, 0.6, 0.4, 0.1])
    )
    row = reach_run.score_table({("buildings", 12): found})[0]
    # All rows: yes 0.9 and 0.6 against no 0.4 and 0.1: each of the 4 pairs is in sequence.
    assert (row["yes"], row["auc"]) == (2, 1.0)
    assert (row["rows_with_fire"], row["yes_with_fire"], row["auc_with_fire"]) == (2, 1, 1.0)


def _year(auc_with_fire: dict, yes: int) -> list[dict]:
    return [
        {"group": "buildings", "hours": 168, "model": model, "yes": yes, "yes_with_fire": yes}
        | {"auc": value, "auc_with_fire": value}
        for model, value in auc_with_fire.items()
    ]


def test_the_hypothesis_needs_a_higher_mean_five_years_and_enough_answers():
    good = {"if_fire": 0.65, "distance": 0.6, "growth_risk": 0.55}
    entry = reach_run.rank_table({year: _year(good, 20) for year in range(2019, 2025)})[0]
    assert (entry["yes"], entry["years_above_distance"], entry["hypothesis"]) == (120, 6, True)
    # The model is below the distance in two years: 4 of 6 years.
    weak = good | {"if_fire": 0.55}
    years = {2019 + i: _year(weak if i < 2 else good, 20) for i in range(6)}
    assert reach_run.rank_table(years)[0]["hypothesis"] is False
    # 60 answers yes in the six years: fewer than 100, thus no answer.
    few = {year: _year(good, 10) for year in range(2019, 2025)}
    assert reach_run.rank_table(few)[0]["hypothesis"] is None


def test_a_higher_auc_that_rounds_to_the_same_number_is_higher():
    close = {"if_fire": 0.60002, "distance": 0.60001, "growth_risk": 0.5}
    entry = reach_run.rank_table({year: _year(close, 20) for year in range(2019, 2025)})[0]
    assert entry["auc_with_fire_if_fire"] == entry["auc_with_fire_distance"] == 0.6
    assert entry["hypothesis"] is True
