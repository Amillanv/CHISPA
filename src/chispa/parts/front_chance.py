"""The chance of a front, for an alert that only GOES started.

The growth forecast is for a front of VIIRS pixels. An alert with only GOES detections has no
front, thus it has no forecast. The question (`docs/method.md` section 7.4): for an alert at
30 minutes after its first detection, with only GOES detections, what is the chance that its
event has a front 24 hours after that detection? A front is a VIIRS pixel of FIRMS that CHISPA
has then. The model is a logistic regression with the inputs of the confidence at that moment,
without the ground that burned before.
"""

from datetime import UTC, datetime

import numpy as np

from chispa import config
from chispa.inputs import alert_moments
from chispa.inputs.alert_detections import FIRST_HOURS
from chispa.inputs.alert_layers import WEATHER_LATE
from chispa.parts import confidence
from chispa.parts import fit as models

NAME = "front_chance"
# The field of the event record with the answer of this part: it stands in the place of the
# forecast of the fronts, which an alert with only GOES detections does not have.
FIELD = "forecast"
CONDITION = "each detection of the alert at the moment is a GOES detection"
OUTCOME = "the event has a VIIRS pixel of FIRMS at the second moment of the alert"
MOMENT = alert_moments.MOMENTS[0]
NAMES = confidence.DETECTIONS + confidence.PLACE + FIRST_HOURS + WEATHER_LATE
# The inputs of a baseline with only the hour of the first detection: how near a VIIRS pass is.
HOUR = ("hour_sin", "hour_cos")
# The values of `config.py` that the fit reads.
CONFIG = ("LOGISTIC_PENALTY", "ALERT_SECOND_MOMENT_H", "POOL_FIT_YEARS")


def keys() -> tuple[str, ...]:
    """Return the moment of the one model."""
    return (MOMENT,)


def name_of(key: str) -> str:
    """Return the name of the model in a saved file."""
    return "front"


def label(key: str) -> str:
    """Return the name of the model in a table."""
    return models.MOMENT_NAMES[key]


def question() -> dict:
    """Return the question of this part as data: the mark of a fitted file comes from it."""
    values = {name: getattr(config, name) for name in CONFIG}
    asked = {"unit": "alert", "condition": CONDITION, "outcome": OUTCOME, "inputs": NAMES}
    return {"part": NAME} | asked | {"config": values}


def only_goes(row: dict) -> bool:
    """Return True if the inputs of a row say one sensor family, and that family is GOES."""
    inputs = row.get("inputs", row)
    return inputs["families"] == 1.0 and inputs["has_abi"] == 1.0


def asked(rows: list[dict], key: str) -> list[dict]:
    """Return the rows that the question is for: an alert at the first moment with only GOES
    detections. A row with no outcome is not one: its second moment is after its year."""
    return [
        row
        for row in rows
        if row["moment_h"] == key and row["front_24h"] is not None and only_goes(row)
    ]


def outcomes(rows: list[dict], key: str) -> np.ndarray:
    """Return the outcome of each row: 1 for an event with a front at the second moment."""
    return np.array([row["front_24h"] for row in rows], dtype=float)


def baselines(key: str) -> dict:
    """Return the baselines of the model: the name of each value that the model must put in a
    better sequence, with the field of a row that has it, or the function that gives it."""
    return models.DETECTIONS | {"hour of the first detection": hour_values}


def fit(rows: list[dict]) -> dict:
    """Return the fitted part from some rows of the pool: the model with the values of its rows
    in sequence, and the baseline with only the hour of the first detection."""
    of_key = asked(rows, MOMENT)
    inputs, had = models.table(of_key, NAMES), outcomes(of_key, MOMENT)
    model = models.logistic(inputs, had, NAMES)
    values = np.sort(models.probability(model, inputs).round(confidence.DIGITS))
    hour = models.logistic(models.table(of_key, HOUR), had, HOUR)
    return {"models": {"front": model | {"reference": values.tolist()}}, "hour": hour}


def values(fitted: dict, rows: list[dict], key: str) -> np.ndarray:
    """Return the chance of a front for each row."""
    model = fitted["models"]["front"]
    return models.probability(model, models.table(rows, tuple(model["inputs"])))


def hour_values(fitted: dict, rows: list[dict]) -> np.ndarray:
    """Return the value of the baseline with only the hour of the first detection."""
    return models.probability(fitted["hour"], models.table(rows, HOUR))


def answer(fitted: dict, row: dict, older: None = None) -> dict | None:
    """Return the answer of this part for the row of one alert, or None: the question is for
    the first moment of an alert with only GOES detections. The chance is for a front before
    the second moment of the alert: `until` has that time."""
    if row["moment_h"] != MOMENT or not only_goes(row):
        return None
    model, value = fitted["models"]["front"], float(values(fitted, [row], MOMENT)[0])
    kind = fitted["answers"]["front"]
    until = row["first_available"] + alert_moments.moment_seconds()[alert_moments.MOMENTS[-1]]
    found = {"chance": round(value, 4) if kind == models.PERCENTAGE else None}
    found |= {"rank": models.rank(model, value)}
    # The text of a time has the form of the store: UTC, to the second.
    return found | {"until": datetime.fromtimestamp(until, UTC).isoformat(timespec="seconds")}


def saved_values(found: dict, key: str) -> dict[str, float]:
    """Return the values of the model in a saved answer of this part, by kind."""
    return models.kinds(found["chance"], found["rank"])


def record(saved: dict[str, dict], event: dict) -> dict | None:
    """Return the chance of a front of an event for its record, or None. It is only for an
    event with no VIIRS pixel of FIRMS, from the time of its file to its end: with such a pixel
    the event has a front, and the question has its answer."""
    front = models.saved_answer(saved.get(MOMENT, {}), NAME)
    if front and not event["has_front"] and event["as_of"] < datetime.fromisoformat(front["until"]):
        return {NAME: front}
    return None
