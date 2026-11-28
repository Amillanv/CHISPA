"""Tests of the level of the chance to come to an asset, with cases small enough for paper."""

import numpy as np

from chispa import config
from chispa.evaluation import reach_level

DAY = 86_400.0
START_2021 = 1_609_459_200.0  # 2021-01-01 00:00 UTC.


def _found(at: list[float], value: list[float], yes: list[bool], base_rate: float = 0.5) -> dict:
    size = len(at)
    return {
        "at": np.array(at),
        "yes": np.array(yes),
        "base_rate": base_rate,
        "values": {
            "trees": np.array(value),
            # The baselines put the first rows last, and give each row one value.
            "distance": np.arange(size, dtype=float),
            "growth_risk": np.full(size, 0.5),
        },
    }


def test_known_outcomes_give_the_factor_and_more_hours_keep_a_larger_chance(monkeypatch):
    monkeypatch.setattr(config, "REACH_GROUPS", {"buildings": ("buildings_1",)})
    monkeypatch.setattr(config, "REACH_HOURS", (12, 24))
    # In 2020, four alerts 300 days before the 2021 alert: their values expected 2, and 4 came.
    old = [START_2021 - 300 * DAY] * 4
    earlier = {
        2020: {
            q: _found(old, [0.5] * 4, [True] * 4) for q in (("buildings", 12), ("buildings", 24))
        },
        2021: {
            ("buildings", 12): _found([START_2021], [0.5], [False]),
            # A value for more hours that is smaller: the recalibration must not keep it smaller.
            ("buildings", 24): _found([START_2021], [0.4], [False]),
        },
    }
    value, factor = reach_level.recalibrated(earlier, 2021)
    # The factor: (4 came + 10) / (2 expected + 10). The odds of 0.5 are 1, thus 14 / 26.
    assert np.allclose(factor[("buildings", 12)], 14 / 12)
    assert np.allclose(value[("buildings", 12)], 14 / 26)
    assert np.allclose(value[("buildings", 24)], 14 / 26)


def _level(year_yes: int, expected: float, skill: float) -> dict:
    level = round(year_yes / expected, 4)
    return {"group": "buildings", "hours": 168, "yes": year_yes, "expected": expected} | {
        "observed_to_expected": level,
        "brier_skill": skill,
        "rows": 100,
    }


def test_a_percentage_needs_the_three_conditions():
    good = reach_level.percentage_table(
        {2021: [_level(20, 22.0, 0.1)], 2022: [_level(30, 28.0, 0.05)]}
    )
    assert good[0]["percentage"] is True and good[0]["observed_to_expected"] == 1.0
    # One year with a level of 0.4: out of the range of one year (0.5 to 2).
    low = reach_level.percentage_table(
        {2021: [_level(8, 20.0, 0.1)], 2022: [_level(30, 28.0, 0.05)]}
    )
    assert low[0]["percentage"] is False and low[0]["level_smallest"] == 0.4
    # One year with a Brier skill score of less than 0.
    worse = reach_level.percentage_table(
        {2021: [_level(20, 22.0, -0.01)], 2022: [_level(30, 28.0, 0.05)]}
    )
    assert worse[0]["percentage"] is False


def test_the_test_needs_enough_answers_and_a_percentage_from_the_development_years():
    yes = [True] * 30 + [False] * 70
    found = {("buildings", 168): _found([0.0] * 100, [0.9] * 30 + [0.1] * 70, yes)}
    level = [_level(30, 30.0, 0.2)]
    passed = [{"group": "buildings", "hours": 168, "percentage": True}]
    row = reach_level.test_table(found, level, passed)[0]
    assert row["auc_trees"] == 1.0 and row["hypothesis_3"] is True and row["hypothesis_4"] is True
    few = reach_level.test_table(found, [_level(29, 30.0, 0.2)], passed)[0]
    assert few["hypothesis_3"] is None and few["hypothesis_4"] is None
    rank = reach_level.test_table(found, level, [passed[0] | {"percentage": False}])[0]
    assert rank["hypothesis_3"] is True and rank["hypothesis_4"] is None
