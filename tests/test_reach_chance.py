"""Tests of the chance that a fire comes to an asset, with cases small enough for paper.

The rows of the last test are synthetic: they test a rule of the values, and give no result.
"""

from pathlib import Path

import numpy as np
import pytest

from chispa import config, reach
from chispa.evaluation import reach_chance, reach_choice, reach_rows
from chispa.grid import Grid

# A layer grid of 4 by 4 cells of 0.01 degree at the equator. Row 0 is the north edge.
GRID = Grid(west=0.0, north=0.04, pixel_deg=0.01, width=4, height=4)
GROUPS = tuple(config.REACH_GROUPS)


def test_the_first_viirs_pixel_of_the_fire_in_the_zone_gives_the_hours(monkeypatch):
    monkeypatch.setattr(reach, "layer_grid", lambda: GRID)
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
    rows = [
        {"at_group": dict.fromkeys(GROUPS, False)} | {"hours": dict.fromkeys(GROUPS, h)}
        for h in hours
    ]
    rows.append({"at_group": dict.fromkeys(GROUPS, True), "hours": dict.fromkeys(GROUPS, 5.0)})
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


def _year(auc: dict, yes: int) -> list[dict]:
    later = {"growth_risk": 3, "regression": 5}
    return [
        {"group": "buildings", "hours": 168, "model": model, "yes": yes, "auc": value}
        | {"top_tenth_later": later.get(model, 0), "brier_skill": 0.1, "expected": float(yes)}
        | {"auc_after_moment": value, "auc_with_fire": value}
        for model, value in auc.items()
    ]


def test_each_question_with_enough_answers_has_the_trees_and_hypothesis_1_needs_five_years():
    good = {"distance": 0.6, "growth_risk": 0.7, "composed": 0.71, "regression": 0.8}
    good["trees"] = 0.805
    # The candidates are below the growth risk in this year.
    weak = good | {"composed": 0.65, "regression": 0.65, "trees": 0.65}
    years = {2019 + i: _year(weak if i < 2 else good, 20) for i in range(6)}
    entry = reach_choice.choice_table(years)[0]
    # The owner chose one model for each question: the trees, also where the regression is near.
    assert entry["yes"] == 120 and entry["chosen"] == "trees"
    assert entry["years_above_growth_risk"] == 4 and entry["hypothesis_1"] is False
    assert entry["top_tenth_later_growth_risk"] == 18
    few = reach_choice.choice_table({year: _year(good, 10) for year in range(2019, 2025)})[0]
    assert few["yes"] == 60 and few["chosen"] is None


def test_a_higher_auc_that_rounds_to_the_same_number_is_higher():
    # The trees are above each baseline by 0.00001 in each year: hypothesis 1 is true.
    close = {"distance": 0.80001, "growth_risk": 0.80001, "composed": 0.8, "regression": 0.8}
    years = {year: _year(close | {"trees": 0.80002}, 20) for year in range(2019, 2025)}
    entry = reach_choice.choice_table(years)[0]
    assert entry["auc_trees"] == entry["auc_distance"] == 0.8
    assert entry["years_above_distance"] == 6 and entry["hypothesis_1"] is True


def test_the_auc_after_the_moment_leaves_out_a_fire_that_was_there():
    # Row 1 came before the moment, row 2 at 10 hours, row 3 at exactly 24 hours, row 4 never.
    hours = np.array([-2.0, 10.0, 24.0, np.inf])
    found = {"hours": hours, "yes": hours <= 168, "base_rate": 0.5}
    # Row 4 has no mapped fire: the AUC with a fire leaves it out.
    found["fire"] = np.array([True, True, True, False])
    found["values"] = dict.fromkeys(
        (*reach_chance.BASELINES, *reach_chance.CANDIDATES), np.array([0.9, 0.1, 0.5, 0.2])
    )
    row = reach_choice.score_table({("buildings", 168): found})[0]
    # All rows: yes 0.9, 0.1, 0.5 against no 0.2. The pairs 0.9 and 0.5 are higher: 2 of 3.
    assert row["yes"] == 3 and np.isclose(row["auc"], 2 / 3)
    # After the moment: 0.1 and 0.5 against 0.2. One of 2.
    assert row["yes_after_moment"] == 2 and row["auc_after_moment"] == 0.5
    # The answer at exactly 24 hours is not later than 24 hours: as in the bands.
    assert row["top_tenth_later"] == 0
    # With a fire: 0.1 and 0.5 are rows yes, and no row is no. The AUC has no value.
    assert row["rows_with_fire"] == 2 and row["auc_with_fire"] is None


def test_a_chance_for_more_hours_is_not_smaller_and_a_row_at_the_group_is_left_out(monkeypatch):
    monkeypatch.setattr(config, "FORECAST_MAX_TREES", 10)
    monkeypatch.setattr(config, "FORECAST_LEAVES", (4,))
    random = np.random.default_rng(0)
    names = set().union(*(reach_chance.group_names(group) for group in GROUPS))

    def row(year: int) -> dict:
        far = random.uniform(0.0, 8.0)
        return {
            "inputs": {name: float(random.normal()) for name in names},
            "km": dict.fromkeys(GROUPS, far),
            "at_group": dict.fromkeys(GROUPS, far < 0.5),
            "hours": dict.fromkeys(GROUPS, float(random.choice([5.0, 20.0, 60.0, 150.0, np.inf]))),
            "size_ha": float(random.choice([0.0, 50.0, 500.0])),
            "matched": False,
            "at": float(random.uniform(0, 1e6)),
            "year": year,
        }

    training = [row(2019 + i % 3) for i in range(300)]
    scored = [row(2023) for _ in range(40)]
    values = reach_chance.year_values(training, scored)
    away = sum(not row["at_group"]["buildings"] for row in scored)
    assert len(values[("buildings", 12)]["yes"]) == away < 40
    for model in reach_chance.CANDIDATES:
        chances = [values[("buildings", hours)]["values"][model] for hours in config.REACH_HOURS]
        assert all((more >= fewer).all() for fewer, more in zip(chances, chances[1:], strict=False))


def test_each_row_of_a_table_has_the_same_columns():
    found = {
        "hours": np.array([5.0, 30.0, np.inf]),
        "yes": np.array([True, False, False]),
        "base_rate": 0.2,
        "fire": np.array([True, True, False]),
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
    assert [entry["chosen"] for entry in choice] == ["trees", None]
    assert len({tuple(entry) for entry in choice}) == 1


def test_a_group_with_no_cell_stops_with_a_message(monkeypatch):
    monkeypatch.setattr(config, "REACH_GROUPS", {"buildings": ("buildings_1",)})
    empty = {"buildings_1": np.zeros((4, 4), dtype=bool)}
    monkeypatch.setattr(reach, "asset_cells", lambda raw_dir, year: empty)
    with pytest.raises(RuntimeError, match="buildings has no cell"):
        reach.group_cells(Path("raw"), 2024)


def test_an_alert_needs_each_hour_of_its_questions_in_its_year(monkeypatch):
    # 2023-12-25 00:00 UTC is 168 hours before the end of 2023: the January pixels are absent.
    last = 1_703_462_400.0
    rows = {reach_rows.FIRST: [{"at": last}, {"at": last + 3600.0}]}
    monkeypatch.setattr(reach_rows, "year_rows", lambda year, store, raw: (rows, "matched"))
    found, _, _ = reach_rows.matched_rows(2023, Path("store"), Path("raw"))
    assert [row["at"] for row in found[reach_rows.FIRST]] == [last]


def test_an_alert_with_a_detection_in_the_zone_is_at_the_group(monkeypatch):
    monkeypatch.setattr(reach, "layer_grid", lambda: GRID)
    monkeypatch.setattr(config, "REACH_COUNT_CELLS", 3)
    buildings = np.zeros((4, 4), dtype=bool)
    buildings[0, 3] = True  # North-east corner. The zone is rows 0 and 1, columns 2 and 3.
    corner = np.array([0.005])  # The centre of the south-west cell (3, 0).
    places = (np.array([0.005, 0.005, 0.035]), np.array([0.005, 0.005, 0.035]))
    own = [
        (np.array([0.005, 0.025]), np.array([0.005, 0.025])),  # The second is in cell (1, 2).
        (corner, corner),
        (np.array([0.035]), np.array([0.035])),
    ]
    facts = reach.place_facts({"buildings": buildings}, places, own)["buildings"]
    assert facts["detections_in_zone"].tolist() == [1, 0, 1]
    assert facts["at_group"].tolist() == [True, False, True]
    # From cell (3, 0) to cell (1, 2): 2 cells north of 1.10574 km and 2 cells east of 1.1132 km.
    assert np.isclose(facts["km"][1], np.hypot(2 * 1.10574, 2 * 1.1132), atol=1e-4)
    assert np.isclose(facts["direction_deg"][1], np.degrees(np.arctan2(1.1132, 1.10574)), atol=0.01)
    assert facts["km"][2] == 0 and np.isnan(facts["direction_deg"][2])
    assert facts["cells"].tolist() == [0, 0, 1]


def test_a_year_with_each_alert_at_the_group_has_no_row_and_no_error(monkeypatch):
    monkeypatch.setattr(config, "FORECAST_MAX_TREES", 5)
    monkeypatch.setattr(config, "FORECAST_LEAVES", (4,))
    monkeypatch.setattr(config, "REACH_GROUPS", {"buildings": ("buildings_1",)})
    names = reach_chance.group_names("buildings")

    def row(year: int, index: int, at_group: bool) -> dict:
        return {
            "inputs": {name: float(index % 7) for name in names},
            "km": {"buildings": 1.0},
            "at_group": {"buildings": at_group},
            "hours": {"buildings": 5.0 if index % 3 == 0 else np.inf},
            "size_ha": 50.0 if index % 2 else 0.0,
            "matched": False,
            "at": float(index),
            "year": year,
        }

    training = [row(2019 + i % 3, i, False) for i in range(60)]
    values = reach_chance.year_values(training, [row(2023, i, True) for i in range(5)])
    assert len(values[("buildings", 12)]["yes"]) == 0
    assert len(values[("buildings", 12)]["values"]["trees"]) == 0


def test_a_second_test_run_stops_before_it_reads_a_row(monkeypatch, tmp_path):
    (tmp_path / "2025").mkdir()
    (tmp_path / "2025" / "reach_test.csv").write_text("group\n")
    monkeypatch.setattr(config, "RESULTS_DIR", tmp_path)
    with pytest.raises(SystemExit, match="ran one time"):
        reach_choice.chance_tables(Path("store"), Path("raw"), test_run=True)
