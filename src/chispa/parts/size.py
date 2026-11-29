"""The size of the fire of an alert, if it is a fire: the chance that it becomes large.

The question (`docs/method.md` section 7.4): for an alert at 30 minutes and at 24 hours after
its first detection, with a new fire of 10 hectares or more, what is the chance that the fire
ends with a limit of hectares or more? The confidence says if the alert has a new fire
(`confidence.py`). This part does not put that question into its answer: it learns only from
the alerts with a new fire, and its value is a probability with that condition. The model is a
logistic regression for each moment and each limit, with the inputs of the confidence.
"""

import numpy as np

from chispa import config
from chispa.inputs import alert_moments
from chispa.parts import confidence
from chispa.parts import fit as models

NAME = "size"
CONDITION = "the alert has a new fire of the minimum area of a counted fire or more"
OUTCOME = "the fire ends with the limit of hectares or more"
# The values of `config.py` that the fit reads.
CONFIG = ("CONFIDENCE_PENALTY", "EVAL_MIN_FIRE_HA", "RISK_LIMITS_HA", "POOL_FIT_YEARS")


def keys() -> list[tuple[str, float]]:
    """Return the moment and the limit of hectares of each model."""
    return [(moment, limit) for moment in alert_moments.MOMENTS for limit in config.RISK_LIMITS_HA]


def name_of(key: tuple[str, float]) -> str:
    """Return the name of the model of one moment and one limit in a saved file."""
    return f"{key[0]}h_{key[1]:g}ha"


def question() -> dict:
    """Return the question of this part as data: the mark of a fitted file comes from it."""
    inputs = {name_of(key): confidence.names(key[0]) for key in keys()}
    values = {name: getattr(config, name) for name in CONFIG}
    asked = {"unit": "alert", "condition": CONDITION, "outcome": OUTCOME, "inputs": inputs}
    return {"part": NAME} | asked | {"config": values}


def asked(rows: list[dict], key: tuple[str, float]) -> list[dict]:
    """Return the rows of one moment that the question is for: an alert with a new fire. The
    alert saw the fire first, thus one fire gives its size to one alert."""
    least = config.EVAL_MIN_FIRE_HA
    return [
        row
        for row in rows
        if row["moment_h"] == key[0] and not row["known"] and row["size_ha"] >= least
    ]


def outcomes(rows: list[dict], key: tuple[str, float]) -> np.ndarray:
    """Return the outcome of each row: 1 for a fire of the limit of hectares or more."""
    return np.array([row["size_ha"] >= key[1] for row in rows], dtype=float)


def fit(rows: list[dict]) -> dict:
    """Return the fitted part from some rows of the pool: one model for each moment and limit,
    each with the values of its rows in sequence. A new value gets its rank from them."""
    fitted = {}
    for key in keys():
        of_key, names = asked(rows, key), confidence.names(key[0])
        inputs = models.table(of_key, names)
        model = models.logistic(inputs, outcomes(of_key, key), names)
        values = np.sort(models.probability(model, inputs).round(confidence.DIGITS))
        fitted[name_of(key)] = model | {"reference": values.tolist()}
    return {"models": fitted}


def values(fitted: dict, rows: list[dict], key: tuple[str, float]) -> np.ndarray:
    """Return the value of the model of one moment and one limit for each row."""
    model = fitted["models"][name_of(key)]
    return models.probability(model, models.table(rows, tuple(model["inputs"])))
