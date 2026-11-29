"""Tests of the live chance that a fire comes to an asset, with cases small enough for paper."""

import numpy as np

from chispa import config, reach_live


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


def _facts(at_group: list[bool]) -> dict:
    count = len(at_group)
    return {
        group: {
            "km": np.array([2.0] * count),
            "direction_deg": np.array([90.4] * count),
            "cells": np.array([3.0] * count),
            "detections_in_zone": np.array([int(at) for at in at_group]),
            "at_group": np.array(at_group),
        }
        for group in ("buildings", "roads")
    }


def test_each_group_has_its_facts_and_a_group_with_trees_has_a_rank_for_each_hours():
    found = reach_live.group_answers(_saved(), _facts([False]), 0, {"detections_log": 0.7})
    buildings, roads = found["groups"]
    assert (buildings["km"], buildings["direction_deg"], buildings["cells_near"]) == (2.0, 90, 3)
    # The value for 24 hours is that of 12 hours, and for 168 hours that of 72 hours (rule 9).
    # 0.1 has 1 of 4 values below it, and 0.3 has 3 of 4.
    assert [one["rank"] for one in buildings["chances"]] == [0.25, 0.25, 0.75, 0.75]
    assert {one["kind"] for one in buildings["chances"]} == {"rank"}
    assert all(one["chance"] is None and one["not_tested"] for one in buildings["chances"])
    # Roads has no trees in this file: the facts only.
    assert roads["chances"] is None and roads["no_chance"] == reach_live.FEW_ANSWERS
    assert found["inputs"]["buildings_km_log"] == round(np.log1p(2.0), 6)


def test_an_alert_at_a_group_gets_the_fact_and_no_chance():
    found = reach_live.group_answers(_saved(), _facts([True]), 0, {"detections_log": 0.7})
    buildings = found["groups"][0]
    assert buildings["at_group"] is True and buildings["detections_in_zone"] == 1
    assert buildings["chances"] is None and buildings["no_chance"] == reach_live.AT_GROUP


def test_a_question_with_hypothesis_1_false_has_no_rank_and_still_lifts_more_hours(monkeypatch):
    monkeypatch.setattr(config, "REACH_NO_CHANCE", (("buildings", 12),))
    found = reach_live.group_answers(_saved(), _facts([False]), 0, {"detections_log": 0.7})
    chances = found["groups"][0]["chances"]
    assert chances[0] == {"hours": 12, "kind": None, "chance": None, "rank": None}
    # The value of 24 hours is still that of 12 hours (0.1), above its own 0.05.
    assert chances[1]["rank"] == 0.25
