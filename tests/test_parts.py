"""Tests of the parts of an alert and of their saved files, with cases small enough for paper."""

import numpy as np

from chispa.parts import confidence, front_chance, size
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
    monkeypatch.setattr("chispa.config.CONFIDENCE_PENALTY", 0.001)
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
    monkeypatch.setattr("chispa.config.RISK_RECALIBRATION_DELAY_DAYS", 1)
    monkeypatch.setattr("chispa.config.RISK_RECALIBRATION_WINDOW_DAYS", 1000)
    monkeypatch.setattr("chispa.config.RISK_RECALIBRATION_PRIOR", 1.0)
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
    monkeypatch.setattr("chispa.config.RISK_LIMITS_HA", (100.0, 1000.0))
    monkeypatch.setattr("chispa.config.CONFIDENCE_PENALTY", 0.001)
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
    monkeypatch.setattr("chispa.config.CONFIDENCE_PENALTY", 0.001)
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
