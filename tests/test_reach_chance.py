"""Tests of the chance that a fire comes to an asset, with cases small enough for paper.

The rows of the last test are synthetic: they test a rule of the values, and give no result.
"""

import numpy as np

from chispa import config
from chispa.evaluation import reach_chance, reach_choice, reach_rows
from chispa.grid import Grid

# A layer grid of 4 by 4 cells of 0.01 degree at the equator. Row 0 is the north edge.
GRID = Grid(west=0.0, north=0.04, pixel_deg=0.01, width=4, height=4)
GROUPS = tuple(config.REACH_GROUPS)


def test_the_first_viirs_pixel_of_the_fire_in_the_zone_gives_the_hours(monkeypatch):
    monkeypatch.setattr(reach_rows, "layer_grid", lambda: GRID)
    zone = np.zeros((4, 4), dtype=bool)
    zone[1, 1] = True
    hour = 3600.0
    detections = {
        "family": np.array(["viirs", "viirs", "abi", "viirs"]),
        # Detections 0 to 2 are in cell (1, 1). Detection 3 is in cell (3, 3), out of the zone.
        "lat": np.array([0.025, 0.025, 0.025, 0.005]),
        "lon": np.array([0.015, 0.015, 0.015, 0.035]),
        "observed": np.array([11 * hour, 31 * hour, 2 * hour, hour]),
    }
    pairs = (np.array([0, 1, 2, 3]), np.array([1, 1, 1, 1]))
    rows = [{"alert": 7, "at": hour}, {"alert": 8, "at": hour}]  # Alert 7 saw fire 1 first.
    hours = reach_rows.arrival_hours(rows, (detections, pairs), {1: 7}, {"buildings": zone})
    # The GOES pixel at 1 hour is not VIIRS. The first VIIRS pixel in the zone is 10 hours later.
    assert hours["buildings"].tolist() == [10.0, np.inf]


def test_a_match_goes_to_the_row_of_the_alert_that_saw_its_fire_first():
    rows = [{"alert": 20240000005}, {"alert": 20240000002}]
    first = {1: 20240000002, 2: 20240000005, 3: 99}
    found = reach_rows.row_of_match(rows, np.array([1, 2, 3, 4]), first)
    # Alert 99 has no row, and fire 4 is not a counted fire.
    assert found.tolist() == [1, 0, -1, -1]


def test_each_answer_is_in_one_band_of_hours():
    hours = (-1.0, 0.0, 12.0, 12.5, 200.0, np.inf)
    rows = [{"km": dict.fromkeys(GROUPS, 1.0), "hours": dict.fromkeys(GROUPS, h)} for h in hours]
    rows.append({"km": dict.fromkeys(GROUPS, 0.0), "hours": dict.fromkeys(GROUPS, 5.0)})  # At it.
    entry = reach_rows.arrival_table(rows)[0]
    assert (entry["rows"], entry["came"], entry["before_moment"]) == (6, 5, 1)
    assert entry["from_0_to_12_h"] == 2 and entry["from_12_to_24_h"] == 1
    assert entry["from_24_to_72_h"] == 0 and entry["after_168_h"] == 1


def test_the_composed_chance_is_the_sum_of_the_classes_times_their_shares():
    learned = {
        "size_ha": np.array([0.0, 0.0, 50.0, 50.0, 500.0, 5000.0]),
        "km": np.array([0.5, 3.0, 0.5, 0.5, 3.0, 3.0]),
    }
    label = np.array([0.0, 0.0, 1.0, 0.0, 1.0, 1.0])
    # Row 1: 0.5 km. Row 2: 20 km, a band with no training row of its class.
    sizes = {10.0: np.array([0.6, 1.0]), 100.0: np.array([0.2, 1.0]), 1000.0: np.array([0.1, 0.0])}
    chance = reach_chance.composed(sizes, np.array([0.5, 20.0]), learned, label)
    # Row 1: 0.4 x 0 (no fire) + 0.4 x 0.5 (10 to 100 ha) + 0.1 x 1 + 0.1 x 1. Row 2: 1 x 1.
    assert np.allclose(chance, [0.4, 1.0])


def test_a_simpler_candidate_near_the_best_is_chosen():
    assert (
        reach_choice._chosen({"composed": 0.7, "regression": 0.80, "trees": 0.805}) == "regression"
    )
    assert reach_choice._chosen({"composed": 0.7, "regression": 0.75, "trees": 0.80}) == "trees"
    assert reach_choice._chosen({"composed": None, "regression": None, "trees": None}) is None


def _year(auc: dict, yes: int) -> list[dict]:
    later = {"growth_risk": 3, "regression": 5}
    return [
        {"group": "buildings", "hours": 168, "model": model, "yes": yes, "auc": value}
        | {"top_tenth_later": later.get(model, 0), "brier_skill": 0.1, "expected": float(yes)}
        for model, value in auc.items()
    ]


def test_the_choice_needs_enough_answers_and_the_hypothesis_needs_five_years():
    good = {"distance": 0.6, "growth_risk": 0.7, "composed": 0.71, "regression": 0.8}
    good["trees"] = 0.805
    # The candidates are below the growth risk in this year.
    weak = good | {"composed": 0.65, "regression": 0.65, "trees": 0.65}
    years = {2019 + i: _year(weak if i < 2 else good, 20) for i in range(6)}
    entry = reach_choice.choice_table(years)[0]
    # Mean AUC: composed 0.69, regression 0.75, trees 0.7533. Regression is in the margin of 0.01.
    assert entry["yes"] == 120 and entry["chosen"] == "regression"
    assert entry["years_above_growth_risk"] == 4 and entry["hypothesis_1"] is False
    assert entry["top_tenth_later_growth_risk"] == 18 and entry["percentage"] is True
    few = reach_choice.choice_table({year: _year(good, 10) for year in range(2019, 2025)})[0]
    assert few["yes"] == 60 and few["chosen"] is None


def test_a_chance_for_more_hours_is_not_smaller_and_a_row_at_the_group_is_left_out(monkeypatch):
    monkeypatch.setattr(config, "FORECAST_MAX_TREES", 10)
    monkeypatch.setattr(config, "FORECAST_LEAVES", (4,))
    random = np.random.default_rng(0)
    names = set().union(*(reach_chance.group_names(group) for group in GROUPS))

    def row(year: int) -> dict:
        far = random.uniform(0.0, 8.0)
        return {
            "inputs": {name: float(random.normal()) for name in names},
            "km": dict.fromkeys(GROUPS, far if far > 0.5 else 0.0),
            "hours": dict.fromkeys(GROUPS, float(random.choice([5.0, 20.0, 60.0, 150.0, np.inf]))),
            "size_ha": float(random.choice([0.0, 50.0, 500.0])),
            "matched": False,
            "year": year,
        }

    training = [row(2019 + i % 3) for i in range(300)]
    scored = [row(2023) for _ in range(40)]
    values = reach_chance.year_values(training, scored)
    away = sum(row["km"]["buildings"] > 0 for row in scored)
    assert len(values[("buildings", 12)]["yes"]) == away < 40
    for model in reach_chance.CANDIDATES:
        chances = [values[("buildings", hours)]["values"][model] for hours in config.REACH_HOURS]
        assert all((more >= fewer).all() for fewer, more in zip(chances, chances[1:], strict=False))


def test_each_row_of_a_table_has_the_same_columns():
    found = {
        "hours": np.array([5.0, 30.0, np.inf]),
        "yes": np.array([True, False, False]),
        "base_rate": 0.2,
        "values": {name: np.array([0.3, 0.2, 0.1]) for name in ("distance", "growth_risk")}
        | {name: np.array([0.5, 0.2, 0.1]) for name in reach_chance.CANDIDATES},
    }
    scored = reach_choice.score_table({("buildings", 12): found, ("buildings", 24): found})
    assert len({tuple(row) for row in scored}) == 1
    # Buildings in 168 hours has enough answers yes for a choice. In 12 hours it has too few.
    many = {"distance": 0.6, "growth_risk": 0.7, "composed": 0.8, "regression": 0.75, "trees": 0.75}
    years = {}
    for year in range(2019, 2025):
        years[year] = _year(many, 20) + [row | {"hours": 12, "yes": 1} for row in _year(many, 20)]
    choice = reach_choice.choice_table(years)
    assert [entry["chosen"] for entry in choice] == ["composed", None]
    assert len({tuple(entry) for entry in choice}) == 1
    # The test table of the scored rows of 168 hours, with the chosen candidate of that question.
    tested = reach_choice.test_table(choice, [row | {"hours": 168} for row in scored])
    assert len(tested) == 1 and set(tested[0]) >= {"auc_chosen", "hypothesis_3"}
