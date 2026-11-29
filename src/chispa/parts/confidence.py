"""The confidence of an alert: the chance that it has a new fire.

The question (`docs/method.md` section 7.4): for an alert at 30 minutes and at 24 hours after
its first detection, with the inputs of its row, what is the chance that it has a new fire of
10 hectares or more, if it is not on a known fire? The model is a logistic regression for each
moment. Its weights come from the rows of the pool. The share of the alerts with a fire changes
with the size of the fire season, and no input has it: thus the answer corrects the level of
its value with the outcomes of the older alerts that are known at the time of an alert.
A later part asks its question "if it is a fire", and this part has that fact.
"""

import numpy as np

from chispa import config
from chispa.inputs import alert_inputs, alert_moments
from chispa.inputs.alert_detections import FIRST_HOURS
from chispa.inputs.alert_layers import BURNED, WEATHER_LATE
from chispa.parts import fit as models

NAME = "confidence"
CONDITION = "the alert is not on a known fire"
OUTCOME = "a new fire of the minimum area of a counted fire or more"
DAY_S = 86_400
# The decimals of a value in a saved file.
DIGITS = 6
# The inputs of each moment. The two last are of the second moment only.
DETECTIONS = ("detections_log", "families", *(f"has_{family}" for family in alert_inputs.FAMILIES))
PLACE = ("has_high", "night", *(f"on_{cover}" for cover in alert_inputs.COVERS), "people_log")
PLACE += ("protected_km_log", "indigenous_km_log", "near_log")
LATER = ("extent_km_log", "has_advance")
# The values of `config.py` that the fit and the answer read.
CONFIG = ("CONFIDENCE_PENALTY", "EVAL_MIN_FIRE_HA", "RISK_RECALIBRATION_DELAY_DAYS")
CONFIG += ("RISK_RECALIBRATION_WINDOW_DAYS", "RISK_RECALIBRATION_PRIOR", "POOL_FIT_YEARS")


def keys() -> tuple[str, ...]:
    """Return the moment of each model."""
    return alert_moments.MOMENTS


def name_of(key: str) -> str:
    """Return the name of the model of one moment in a saved file."""
    return key


def names(moment: str) -> tuple[str, ...]:
    """Return the names of the inputs of the model of one moment."""
    later = LATER if moment == alert_moments.MOMENTS[-1] else ()
    return DETECTIONS + PLACE + later + FIRST_HOURS + WEATHER_LATE + BURNED


def question() -> dict:
    """Return the question of this part as data: the mark of a fitted file comes from it."""
    inputs = {moment: names(moment) for moment in alert_moments.MOMENTS}
    values = {name: getattr(config, name) for name in CONFIG}
    asked = {"unit": "alert", "condition": CONDITION, "outcome": OUTCOME, "inputs": inputs}
    return {"part": NAME} | asked | {"config": values}


def asked(rows: list[dict], moment: str) -> list[dict]:
    """Return the rows of one moment that the question is for: not on a known fire."""
    return [row for row in rows if row["moment_h"] == moment and not row["known"]]


def outcomes(rows: list[dict], key: str) -> np.ndarray:
    """Return the outcome of each row: 1 for a new fire of the minimum area or more. It is the
    same for each moment."""
    return np.array([row["size_ha"] >= config.EVAL_MIN_FIRE_HA for row in rows], dtype=float)


def fit(rows: list[dict]) -> dict:
    """Return the fitted part from some rows of the pool: one model for each moment, each with
    the values of its rows in sequence. A new value gets its rank from them."""
    fitted = {}
    for moment in alert_moments.MOMENTS:
        of_moment = asked(rows, moment)
        inputs = models.table(of_moment, names(moment))
        model = models.logistic(inputs, outcomes(of_moment, moment), names(moment))
        values = np.sort(models.probability(model, inputs).round(DIGITS))
        fitted[moment] = model | {"reference": values.tolist()}
    return {"models": fitted}


def values(fitted: dict, rows: list[dict], moment: str) -> np.ndarray:
    """Return the value of the model of one moment for each row, before the recalibration."""
    model = fitted["models"][moment]
    return models.probability(model, models.table(rows, tuple(model["inputs"])))


def with_percentage(rows: list[dict]) -> np.ndarray:
    """Return True for each row that can get a percentage. An alert with only GOES rows of INPE
    gets a rank only: when a row of a different source joins it, it gets a percentage."""
    return np.array([not row["only_inpe_goes"] for row in rows], dtype=bool)


def factors(times: np.ndarray, past: dict[str, np.ndarray]) -> np.ndarray:
    """Return the factor of each alert from the known outcomes of the alerts before it.

    `past` has the time, the value and the outcome of the older alerts. An outcome is known if
    its alert is older than the delay, and it counts if it is in the window. The factor is the
    alerts with the outcome that came, divided by those that the values expected. The prior is
    added to the two: with few known outcomes, the factor stays near 1.
    """
    order = np.argsort(past["time"], kind="stable")
    ordered = past["time"][order]
    came = np.concatenate([[0.0], np.cumsum(past["large"][order])])
    expected = np.concatenate([[0.0], np.cumsum(past["value"][order])])
    delay = config.RISK_RECALIBRATION_DELAY_DAYS * DAY_S
    window = config.RISK_RECALIBRATION_WINDOW_DAYS * DAY_S
    newest = np.searchsorted(ordered, times - delay, side="right")
    oldest = np.searchsorted(ordered, times - window, side="right")
    prior = config.RISK_RECALIBRATION_PRIOR
    return (came[newest] - came[oldest] + prior) / (expected[newest] - expected[oldest] + prior)


def recalibrate(found: np.ndarray, factor: np.ndarray) -> np.ndarray:
    """Return the values with their odds multiplied by the factor."""
    return found * factor / (1 - found + found * factor)
