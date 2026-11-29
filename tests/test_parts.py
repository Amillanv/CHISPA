"""Tests of the parts of an alert and of their saved files, with cases small enough for paper."""

from datetime import timedelta

import numpy as np

from chispa.parts import confidence, front_chance, reach, size
from chispa.parts import fit as models


def row(moment: str, size_ha: float, known: bool = False, **inputs: float) -> dict:
    """A row of the pool with each input of the confidence at 0, but those of the test."""
    found = dict.fromkeys(confidence.names("24"), 0.0) | inputs
    found |= {"moment_h": moment, "size_ha": size_ha, "known": known, "only_inpe_goes": False}
    return found


def test_question_of_the_confidence_has_the_inputs_of_each_moment():
    # The second moment has the two inputs that need a later pass.
    first, later = confidence.names("0"), confidence.names("24")
    assert (len(first), len(later)) == (34, 36)
    assert set(later) - set(first) == {"extent_km_log", "has_advance"}
    # The calendar and the fire power are not inputs: the weather and the hours replaced them.
    assert not {"season_sin", "power_log"} & set(later)
    asked = confidence.question()
    assert (asked["part"], asked["unit"]) == ("confidence", "alert")
    assert asked["inputs"]["0"] == first


def test_confidence_learns_only_from_the_alerts_of_its_condition(monkeypatch):
    monkeypatch.setattr("chispa.config.EVAL_MIN_FIRE_HA", 10.0)
    monkeypatch.setattr("chispa.config.LOGISTIC_PENALTY", 0.001)
    # 20 alerts at 30 minutes. A fire of 10 hectares or more came for the alerts with many
    # detections. Two more alerts are on a known fire: the question is not for them.
    rows = [row("0", 50.0 if i % 2 else 0.0, detections_log=float(i % 2)) for i in range(20)]
    rows += [row("0", 500.0, known=True), row("0", 0.0, known=True)]
    rows += [row("24", 9.0, detections_log=1.0), row("24", 0.0)]
    assert len(confidence.asked(rows, "0")) == 20
    assert confidence.outcomes(confidence.asked(rows, "24"), "24").tolist() == [0.0, 0.0]
    fitted = confidence.fit(rows)
    model = fitted["models"]["0"]
    assert model["base_rate"] == 0.5 and len(model["reference"]) == 20
    value = confidence.values(fitted, [row("0", 0.0, detections_log=1.0), row("0", 0.0)], "0")
    assert value[0] > 0.9 and value[1] < 0.1
    # A row of an alert of now has its inputs in one field.
    live = {"inputs": row("0", 0.0, detections_log=1.0)}
    assert confidence.values(fitted, [live], "0")[0] == value[0]


def test_factor_of_an_alert_reads_only_the_outcomes_that_are_known(monkeypatch):
    monkeypatch.setattr("chispa.config.CONFIDENCE_RECALIBRATION_DELAY_DAYS", 1)
    monkeypatch.setattr("chispa.config.CONFIDENCE_RECALIBRATION_WINDOW_DAYS", 1000)
    monkeypatch.setattr("chispa.config.CONFIDENCE_RECALIBRATION_PRIOR", 1.0)
    day = 86_400.0
    # Four older alerts on the days 0 to 3, each with the value 0.5. One had the outcome.
    past = {"time": np.array([0.0, day, 2 * day, 3 * day]), "value": np.full(4, 0.5)}
    past |= {"large": np.array([1.0, 0.0, 0.0, 0.0])}
    # On the day 10 each outcome is known: (1 + 1) / (2 + 1). The odds 1 become 2/3.
    factor = confidence.factors(np.array([10 * day]), past)
    assert np.isclose(factor[0], 2 / 3)
    assert np.isclose(confidence.recalibrate(np.array([0.5]), factor)[0], 0.4)
    # On the day 2 only the alerts of the days 0 and 1 are known: (1 + 1) / (1 + 1).
    assert confidence.factors(np.array([2 * day]), past)[0] == 1.0


def test_live_answer_uses_a_file_only_with_the_mark_of_the_question_of_now(tmp_path, monkeypatch):
    monkeypatch.setattr("chispa.config.MODELS_DIR", tmp_path)
    asked = {"part": "confidence", "inputs": ["x"], "config": {"EVAL_MIN_FIRE_HA": 10.0}}
    assert models.load("confidence", asked) is None
    path = models.save("confidence", {"models": {"0": {"weights": [1.0]}}}, asked)
    assert path == tmp_path / "confidence.json"
    assert models.load("confidence", asked)["models"] == {"0": {"weights": [1.0]}}
    # A change of an input or of a value of the configuration makes the file old.
    assert models.load("confidence", asked | {"inputs": ["x", "y"]}) is None
    assert models.load("confidence", asked | {"config": {"EVAL_MIN_FIRE_HA": 5.0}}) is None
    # The file of a different part stays as it is.
    models.save("size", {"models": {}}, {"part": "size"})
    assert models.load("confidence", asked) is not None


def test_size_learns_only_from_the_alerts_with_a_new_fire(monkeypatch):
    monkeypatch.setattr("chispa.config.EVAL_MIN_FIRE_HA", 10.0)
    monkeypatch.setattr("chispa.config.SIZE_LIMITS_HA", (100.0, 1000.0))
    monkeypatch.setattr("chispa.config.LOGISTIC_PENALTY", 0.001)
    assert size.keys() == [("0", 100.0), ("0", 1000.0), ("24", 100.0), ("24", 1000.0)]
    assert size.name_of(("24", 1000.0)) == "24h_1000ha"
    # 20 alerts with a new fire: the fires with many detections ended with 500 hectares.
    rows = [row("0", 500.0 if i % 2 else 20.0, detections_log=float(i % 2)) for i in range(20)]
    # The question is not for an alert with no fire, with a fire below the minimum area, or
    # on a known fire.
    rows += [row("0", 0.0), row("0", 9.0), row("0", 5000.0, known=True)]
    rows += [row("24", 20.0), row("24", 2000.0, detections_log=1.0)]
    key = ("0", 100.0)
    assert len(size.asked(rows, key)) == 20
    assert size.outcomes(size.asked(rows, key), key).sum() == 10
    assert size.outcomes(size.asked(rows, ("0", 1000.0)), ("0", 1000.0)).sum() == 0
    fitted = size.fit(rows)
    assert fitted["models"]["0h_100ha"]["base_rate"] == 0.5
    value = size.values(fitted, [row("0", 20.0, detections_log=1.0), row("0", 20.0)], key)
    assert value[0] > 0.9 and value[1] < 0.1
    # The inputs are those of the confidence at the same moment.
    assert size.question()["inputs"]["24h_100ha"] == confidence.names("24")


def test_chance_of_a_front_is_for_an_alert_with_only_goes_detections(monkeypatch):
    monkeypatch.setattr("chispa.config.LOGISTIC_PENALTY", 0.001)
    goes = {"families": 1.0, "has_abi": 1.0}
    # 20 alerts with only GOES detections: the alerts near a VIIRS pass got a front.
    rows = [
        row("0", 0.0, **goes, hour_sin=float(i % 2)) | {"front_24h": bool(i % 2)} for i in range(20)
    ]
    # The question is not for an alert with a VIIRS detection, for the second moment, or for an
    # alert with no outcome: its second moment is after its year.
    rows += [row("0", 0.0, families=2.0, has_abi=1.0, has_viirs=1.0) | {"front_24h": True}]
    rows += [row("24", 0.0, **goes) | {"front_24h": True}]
    rows += [row("0", 0.0, **goes) | {"front_24h": None}]
    assert len(front_chance.asked(rows, "0")) == 20
    assert front_chance.outcomes(front_chance.asked(rows, "0"), "0").sum() == 10
    fitted = front_chance.fit(rows)
    assert fitted["models"]["front"]["base_rate"] == 0.5
    near, far = row("0", 0.0, **goes, hour_sin=1.0), row("0", 0.0, **goes)
    value = front_chance.values(fitted, [near, far], "0")
    assert value[0] > 0.9 and value[1] < 0.1
    # The baseline has only the hour of the first detection: here it has the same sequence.
    hour = front_chance.hour_values(fitted, [near, far])
    assert hour[0] > hour[1]
    # The inputs do not have the ground that burned before.
    assert len(front_chance.NAMES) == 30 and "burned_times" not in front_chance.NAMES


class Fixed:
    """Trees that give the same chance to each row."""

    def __init__(self, chance: float) -> None:
        self.chance = chance

    def predict_proba(self, inputs: np.ndarray) -> np.ndarray:
        return np.column_stack(
            [np.full(len(inputs), 1 - self.chance), np.full(len(inputs), self.chance)]
        )


def reach_row(hours: float | None, size_ha: float = 50.0, **more: object) -> dict:
    """A row of the pool at the first moment with a new fire, and its hours to the buildings."""
    found = dict.fromkeys(reach.names("buildings"), 0.0) | {"moment_h": "0", "year": 2020}
    found |= {"size_ha": size_ha, "known": False, "at_buildings": False}
    return found | {"hours_buildings": hours} | more


def test_question_of_the_reach_is_for_an_alert_with_a_fire_that_is_not_at_the_group(monkeypatch):
    monkeypatch.setattr("chispa.config.EVAL_MIN_FIRE_HA", 10.0)
    monkeypatch.setattr("chispa.config.REACH_GROUPS", {"buildings": ("buildings_1",)})
    monkeypatch.setattr("chispa.config.REACH_HOURS", (12, 24))
    assert reach.keys() == [("buildings", 12), ("buildings", 24)]
    assert reach.name_of(("buildings", 24)) == "buildings_24h"
    # The distance of the place to protected land, and the distance to the zone of the group.
    assert {"protected_km_log", "buildings_zone_km_log"} <= set(reach.names("buildings"))
    rows = [reach_row(5.0), reach_row(20.0), reach_row(np.inf), reach_row(-3.0)]
    # Not rows of the question: no fire, at the group, on a known fire, no outcome, a later moment.
    rows += [reach_row(5.0, size_ha=0.0), reach_row(5.0, at_buildings=True)]
    rows += [reach_row(5.0, known=True), reach_row(None), reach_row(5.0, moment_h="24")]
    # The models learn from the 4 first rows. A pixel in the zone before the moment is an
    # answer that is known: that row is not scored.
    assert len(reach.learns(rows, "buildings")) == 4
    asked = reach.asked(rows, ("buildings", 12))
    assert [row["hours_buildings"] for row in asked] == [5.0, 20.0, np.inf]
    assert reach.outcomes(asked, ("buildings", 12)).tolist() == [1.0, 0.0, 0.0]
    assert reach.outcomes(asked, ("buildings", 24)).tolist() == [1.0, 1.0, 0.0]


def test_value_of_the_reach_for_more_hours_is_not_smaller(monkeypatch):
    monkeypatch.setattr("chispa.config.EVAL_MIN_FIRE_HA", 10.0)
    monkeypatch.setattr("chispa.config.REACH_GROUPS", {"buildings": ("buildings_1",)})
    monkeypatch.setattr("chispa.config.REACH_HOURS", (2, 12, 24))
    # Four alerts with a fire: the pixel in the zone came after 5, 20 and 30 hours, or not.
    rows = [reach_row(5.0), reach_row(20.0), reach_row(np.inf), reach_row(30.0)]
    # The trees of 12 hours give 0.3, and those of 24 hours give 0.2.
    chances = iter([0.3, 0.2])
    monkeypatch.setattr(reach.models, "trees", lambda *_: Fixed(next(chances)))
    fitted = reach.fit(rows)
    # No fire came in 2 hours: with one answer, the model has no trees and gives that answer.
    first = fitted["models"]["buildings_2h"]
    assert (first["trees"], first["base_rate"]) == (None, 0.0)
    found = [float(reach.values(fitted, rows[:1], ("buildings", h))[0]) for h in (2, 12, 24)]
    # A fire that comes in 12 hours also comes in 24 hours: the value stays 0.3.
    assert found == [0.0, 0.3, 0.3]
    assert fitted["models"]["buildings_12h"]["base_rate"] == 0.25
    assert fitted["models"]["buildings_24h"]["reference"] == [0.3] * 4
    # A row of an alert of now has its inputs in one field.
    live = {"inputs": dict.fromkeys(reach.names("buildings"), 0.0)}
    assert float(reach.values(fitted, [live], ("buildings", 12))[0]) == 0.3


def test_answer_of_the_confidence_has_a_chance_only_for_an_alert_that_can_get_one(monkeypatch):
    monkeypatch.setattr("chispa.config.CONFIDENCE_RECALIBRATION_DELAY_DAYS", 1)
    monkeypatch.setattr("chispa.config.CONFIDENCE_RECALIBRATION_WINDOW_DAYS", 1000)
    monkeypatch.setattr("chispa.config.CONFIDENCE_RECALIBRATION_PRIOR", 1.0)
    names = confidence.names("0")
    # The model gives each alert the value 0.5. One input has a weight, and the row has the mean.
    model = {"inputs": list(names), "mean": [0.0] * 34, "spread": [1.0] * 34, "start": 0.0}
    model |= {"weights": [2.0] + [0.0] * 33, "reference": [0.1, 0.4, 0.6, 0.9]}
    fitted = {"models": {"0": model}, "answers": {"0": "a percentage"}}
    day = 86_400.0
    # Four older alerts expected 2.0 alerts with a fire, and 1 came: the factor is 2/3.
    older = {"0": {"time": np.arange(4) * day, "value": np.full(4, 0.5)}}
    older["0"] |= {"large": np.array([1.0, 0.0, 0.0, 0.0])}
    live = {"moment_h": "0", "at": 10 * day, "only_inpe_goes": False, "near_earlier": False}
    live |= {"inputs": dict.fromkeys(names, 0.0)}
    found = confidence.answer(fitted, live, older)
    assert (found["chance"], found["factor"], found["no_percentage"]) == (0.4, 0.6667, None)
    # 2 of the 4 alerts of the fit had a value below 0.5.
    assert found["rank"] == 0.5
    assert found["largest_effects"][0] == {"input": "detections_log", "effect": 0.0}
    # An alert near an earlier alert gets the rank and no chance.
    near = confidence.answer(fitted, live | {"near_earlier": True}, older)
    assert (near["chance"], near["no_percentage"], near["rank"]) == (
        None,
        "near an earlier alert",
        0.5,
    )
    # A moment whose percentage does not keep its conditions gives a rank for each alert.
    ranked = confidence.answer(fitted | {"answers": {"0": "a rank"}}, live, older)
    assert (ranked["chance"], ranked["no_percentage"]) == (None, confidence.NO_TEST)


def test_older_alerts_of_the_factor_are_those_that_a_live_alert_can_be():
    rows = [row("0", 50.0) | {"at": 5.0, "near_earlier": False}]
    rows += [row("0", 0.0, known=True) | {"at": 6.0, "near_earlier": False}]
    rows += [row("0", 50.0) | {"at": 7.0, "near_earlier": True}]
    rows += [row("0", 50.0) | {"at": 8.0, "near_earlier": False, "only_inpe_goes": True}]
    model = {"inputs": [], "mean": [], "spread": [], "start": 0.0, "weights": []}
    found = confidence.past({"models": {"0": model, "24": model}}, rows)
    # The alert on a known fire by the map is in the group: a live alert does not have the map.
    assert found["0"]["time"].tolist() == [5.0, 6.0]
    assert (found["0"]["large"].tolist(), found["0"]["value"].tolist()) == ([1.0, 0.0], [0.5, 0.5])
    assert len(found["24"]["time"]) == 0


def test_answers_of_the_size_and_of_the_front_are_for_their_conditions(monkeypatch):
    monkeypatch.setattr("chispa.config.SIZE_LIMITS_HA", (100.0, 1000.0))
    monkeypatch.setattr("chispa.config.PASS_GAP", timedelta(minutes=30))
    monkeypatch.setattr("chispa.config.ALERT_SECOND_MOMENT_H", 24)
    names = confidence.names("24")
    model = {"inputs": list(names), "mean": [0.0] * 36, "spread": [1.0] * 36, "start": 0.0}
    model |= {"weights": [0.0] * 36, "reference": [0.1, 0.4, 0.6, 0.9]}
    kinds = {"24h_100ha": "a percentage", "24h_1000ha": "a rank"}
    fitted = {"models": dict.fromkeys(kinds, model), "answers": kinds}
    live = {"moment_h": "24", "inputs": dict.fromkeys(names, 0.0)}
    found = size.answer(fitted, live)
    # A chance only for the model with a percentage, and a rank for each.
    assert found["limits"] == [
        {"limit_ha": 100.0, "chance_if_fire": 0.5, "rank_if_fire": 0.5},
        {"limit_ha": 1000.0, "chance_if_fire": None, "rank_if_fire": 0.5},
    ]
    assert found["condition"] == size.CONDITION
    front = {"inputs": list(front_chance.NAMES), "mean": [0.0] * 30, "spread": [1.0] * 30}
    front |= {"start": 0.0, "weights": [0.0] * 30, "reference": [0.1, 0.4, 0.6, 0.9]}
    fitted = {"models": {"front": front}, "answers": {"front": "a percentage"}}
    goes = dict.fromkeys(front_chance.NAMES, 0.0) | {"families": 1.0, "has_abi": 1.0}
    live = {"moment_h": "0", "first_available": 1_723_708_800, "inputs": goes}
    # The chance is for a front before the second moment: 24 hours after the first detection.
    assert front_chance.answer(fitted, live) == {
        "chance": 0.5,
        "rank": 0.5,
        "until": "2024-08-16T08:00:00+00:00",
    }
    # The question is not for an alert with a VIIRS detection, or for the second moment.
    assert front_chance.answer(fitted, live | {"inputs": goes | {"families": 2.0}}) is None
    assert front_chance.answer(fitted, live | {"moment_h": "24"}) is None


def test_answer_of_the_reach_has_the_facts_of_each_group_and_a_rank_or_the_reason(monkeypatch):
    monkeypatch.setattr("chispa.config.REACH_GROUPS", {"buildings": ("buildings_1",)})
    monkeypatch.setattr("chispa.config.REACH_HOURS", (12, 24))
    model = {"inputs": list(reach.names("buildings")), "trees": Fixed(0.3), "base_rate": 0.1}
    model |= {"reference": [0.1, 0.2, 0.4, 0.5]}
    kinds = {"buildings_12h": "no rank: the distance alone does as well", "buildings_24h": "a rank"}
    fitted = {"models": dict.fromkeys(kinds, model), "answers": kinds}
    facts = {"km": 2.345, "direction_deg": 90.4, "cells": 3, "detections_in_zone": 0}
    live = {"moment_h": "0", "inputs": dict.fromkeys(reach.names("buildings"), 0.0)}
    live |= {"assets": {"buildings": facts | {"at_group": False}}}
    found = reach.answer(fitted, live)["groups"][0]
    assert (found["km"], found["direction_deg"], found["cells_near"]) == (2.35, 90, 3)
    # 2 of the 4 rows of the fit had a value below 0.3.
    assert found["hours"] == [
        {"hours": 12, "rank_if_fire": None, "no_rank": "the distance alone does as well"},
        {"hours": 24, "rank_if_fire": 0.5, "no_rank": None},
    ]
    # An alert at the group gives that as a fact, and it has no rank.
    live["assets"]["buildings"]["at_group"] = True
    at_group = reach.answer(fitted, live)["groups"][0]
    assert [one["no_rank"] for one in at_group["hours"]] == [reach.AT_GROUP] * 2
    # The question is for the first moment.
    assert reach.answer(fitted, live | {"moment_h": "24"}) is None


def test_model_gives_a_higher_probability_where_the_input_goes_with_a_match(monkeypatch):
    monkeypatch.setattr("chispa.config.LOGISTIC_PENALTY", 0.001)
    # One input. A match is more frequent where the input is 1.
    table = np.array([[0.0]] * 10 + [[1.0]] * 10)
    matched = np.array([0.0] * 8 + [1.0] * 2 + [0.0] * 2 + [1.0] * 8)
    model = models.logistic(table, matched, ("x",))
    low, high = models.probability(model, np.array([[0.0], [1.0]]))
    assert model["weights"][0] > 0
    assert (round(float(low), 1), round(float(high), 1)) == (0.2, 0.8)
