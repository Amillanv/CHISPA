"""Tests of the live chance that a fire comes to an asset, with cases small enough for paper."""

import numpy as np

from chispa import reach_live
from tests.test_alert_inputs import FIRST_ID, GOES, layers, record_of, store_of
from tests.test_fusion import VIIRS


class Fixed:
    """Trees that give the same value to each row."""

    def __init__(self, value: float) -> None:
        self.value = value

    def predict_proba(self, table: np.ndarray) -> np.ndarray:
        return np.column_stack(
            [np.full(len(table), 1 - self.value), np.full(len(table), self.value)]
        )


def _saved() -> dict:
    trees = {12: Fixed(0.1), 24: Fixed(0.05), 72: Fixed(0.3), 168: Fixed(0.2)}
    return {
        "made_at": "2026-11-28T00:00:00+00:00",
        "names": {"buildings": ("detections_log", "buildings_km_log", "buildings_cells_log")},
        "trees": {"buildings": trees},
        "reference": {"buildings": dict.fromkeys(trees, np.array([0.0, 0.1, 0.2, 0.4]))},
    }


def _facts(at_group: bool) -> dict:
    return {
        group: {
            "km": 2.0,
            "direction_deg": 90.4,
            "cells": 3,
            "detections_in_zone": int(at_group),
            "at_group": at_group,
        }
        for group in ("buildings", "roads", "power_lines")
    }


def test_each_group_has_its_facts_and_a_group_with_a_rank_has_a_rank_for_each_hours():
    found = reach_live.group_answers(_saved(), _facts(False), {"detections_log": 0.7})
    buildings, roads, power_lines = found["groups"]
    assert (buildings["km"], buildings["direction_deg"], buildings["cells_near"]) == (2.0, 90, 3)
    # The value for 24 hours is that of 12 hours, and for 168 hours that of 72 hours (rule 9).
    # 0.1 has 1 of 4 values below it, and 0.3 has 3 of 4.
    ranks = buildings["ranks_if_fire"]
    assert [one["rank"] for one in ranks] == [0.25, 0.25, 0.75, 0.75]
    assert all(one["kind"] == "rank" and one["not_tested"] for one in ranks)
    # For roads the distance is the answer, and power lines have too few answers: facts only.
    assert roads["ranks_if_fire"] is None and roads["no_rank"] == reach_live.DISTANCE_ONLY
    assert power_lines["no_rank"] == reach_live.FEW_ANSWERS
    assert found["inputs"]["buildings_km_log"] == round(np.log1p(2.0), 6)


def test_an_alert_at_a_group_gets_the_fact_and_no_rank():
    found = reach_live.group_answers(_saved(), _facts(True), {"detections_log": 0.7})
    buildings = found["groups"][0]
    assert buildings["at_group"] is True and buildings["detections_in_zone"] == 1
    assert buildings["ranks_if_fire"] is None and buildings["no_rank"] == reach_live.AT_GROUP


def test_answer_of_an_alert_has_the_facts_of_the_detections_of_its_first_moment(tmp_path):
    span = record_of(store_of(tmp_path, [GOES, VIIRS]), tmp_path).span
    grown = {"moment_at": "at", "detections": 1, "inputs": {"detections_log": 0.7}}
    ready = [(FIRST_ID, grown)]
    found = reach_live.answers(span, ready, _saved(), layers().assets)[0]
    assert (found["alert"], found["moment_h"], found["detections"]) == (FIRST_ID, "0", 1)
    assert found["first_lat"] == GOES.lat
    # The one cell of each group is 2 cells north and 2 cells west of the alert.
    roads = next(one for one in found["groups"] if one["group"] == "roads")
    assert (roads["at_group"], roads["cells_near"], roads["no_rank"]) == (
        False,
        1,
        reach_live.DISTANCE_ONLY,
    )
    assert roads["km"] > 100 and 270 < roads["direction_deg"] < 360
    # Buildings have a rank: the trees read the inputs of the growth risk and of the group.
    buildings = next(one for one in found["groups"] if one["group"] == "buildings")
    assert [one["hours"] for one in buildings["ranks_if_fire"]] == [12, 24, 72, 168]
    assert sorted(found["inputs"])[:2] == ["buildings_cells_log", "buildings_km_log"]
    # An alert with no growth risk has no answer, for the same reason.
    none = reach_live.answers(span, [(FIRST_ID, {"no_answer": "why"})], _saved(), None)[0]
    assert (none["no_answer"], "groups" in none) == ("why", False)
