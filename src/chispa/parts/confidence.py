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
FIELD = "confidence"  # The field of the event record with the answer of this part.
CONDITION = "the alert is not on a known fire"
OUTCOME = "a new fire of the minimum area of a counted fire or more"
DAY_S = 86_400
DIGITS = models.DIGITS
# Why an alert gets a rank and no percentage (`docs/method.md` sections 11.24 and 11.35).
ONLY_GOES = "only GOES rows of INPE"
NEAR_EARLIER = "near an earlier alert"
NO_TEST = "the level of the value does not keep the conditions of a percentage"
# The two values of a model after its recalibration, in the table of scores: for the alerts
# that are not on a known fire by the map, and for the alerts that a live alert can be
# (`asked_live`). A live alert gets the second: the kind of its answer comes from that value.
PERCENTAGE, LIVE = "percentage", "percentage, mark of the detections"
LIVE_VALUE = LIVE
# The inputs of each moment. The two last are of the second moment only.
DETECTIONS = ("detections_log", "families", *(f"has_{family}" for family in alert_inputs.FAMILIES))
PLACE = ("has_high", "night", *(f"on_{cover}" for cover in alert_inputs.COVERS), "people_log")
PLACE += ("protected_km_log", "indigenous_km_log", "near_log")
LATER = ("extent_km_log", "has_advance")
# The values of `config.py` that the fit and the answer read.
CONFIG = ("LOGISTIC_PENALTY", "EVAL_MIN_FIRE_HA", "CONFIDENCE_RECALIBRATION_DELAY_DAYS")
CONFIG += (
    "CONFIDENCE_RECALIBRATION_WINDOW_DAYS",
    "CONFIDENCE_RECALIBRATION_PRIOR",
    "POOL_FIT_YEARS",
)


def keys() -> tuple[str, ...]:
    """Return the moment of each model."""
    return alert_moments.MOMENTS


def name_of(key: str) -> str:
    """Return the name of the model of one moment in a saved file."""
    return key


def label(key: str) -> str:
    """Return the name of a model in a table."""
    return models.MOMENT_NAMES[key]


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


def asked_live(rows: list[dict], moment: str) -> list[dict]:
    """Return the rows of one moment that a live alert can be when it gets a percentage: not
    near an earlier alert. A live alert does not have the map, thus it does not know if it is
    on a known fire: the mark of the detections stands in for that."""
    return [row for row in rows if row["moment_h"] == moment and not row["near_earlier"]]


def outcomes(rows: list[dict], key: str) -> np.ndarray:
    """Return the outcome of each row: 1 for a new fire of the minimum area or more. It is the
    same for each moment."""
    return np.array([row["size_ha"] >= config.EVAL_MIN_FIRE_HA for row in rows], dtype=float)


def baselines(key: str) -> dict:
    """Return the baselines of the model of one moment: the name of each value that the model
    must put in a better sequence, with the field of a row that has it."""
    return {"level of the fusion": "level"} | models.DETECTIONS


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
    delay = config.CONFIDENCE_RECALIBRATION_DELAY_DAYS * DAY_S
    window = config.CONFIDENCE_RECALIBRATION_WINDOW_DAYS * DAY_S
    newest = np.searchsorted(ordered, times - delay, side="right")
    oldest = np.searchsorted(ordered, times - window, side="right")
    prior = config.CONFIDENCE_RECALIBRATION_PRIOR
    return (came[newest] - came[oldest] + prior) / (expected[newest] - expected[oldest] + prior)


def recalibrate(found: np.ndarray, factor: np.ndarray) -> np.ndarray:
    """Return the values with their odds multiplied by the factor."""
    return found * factor / (1 - found + found * factor)


def past(fitted: dict, rows: list[dict]) -> dict[str, dict]:
    """Return, for each moment, the older alerts that the factor of a live alert reads: the
    time, the value and the outcome of each row that a live alert with a percentage can be.
    `rows` has the rows of the pool of the last years, with their outcomes."""
    found = {}
    for moment in alert_moments.MOMENTS:
        group = [row for row in asked_live(rows, moment) if not row["only_inpe_goes"]]
        found[moment] = {
            "time": np.array([row["at"] for row in group], dtype=float),
            "value": values(fitted, group, moment),
            "large": outcomes(group, moment),
        }
    return found


def answer(fitted: dict, row: dict, older: dict[str, dict]) -> dict:
    """Return the answer of this part for the row of one alert at one moment.

    The rank is for each alert. The chance is the value with the factor of the older alerts at
    the time of the moment (`past`). An alert near an earlier alert, or with only GOES rows of
    INPE, gets no chance, and so does a moment whose percentage does not keep its conditions
    in the table `scores`. The answer names the three inputs with the largest effect.
    """
    moment = row["moment_h"]
    model, value = fitted["models"][moment], float(values(fitted, [row], moment)[0])
    reason = ONLY_GOES if row["only_inpe_goes"] else NEAR_EARLIER if row["near_earlier"] else None
    if fitted["answers"][moment] != models.PERCENTAGE:
        reason = reason or NO_TEST
    factor = float(factors(np.array([row["at"]], dtype=float), older[moment])[0])
    chance = None if reason else round(float(recalibrate(np.array([value]), factor)[0]), 4)
    found = {"chance": chance, "no_percentage": reason, "rank": models.rank(model, value)}
    found |= {"reference_alerts": len(model["reference"]), "factor": round(factor, 4)}
    return found | {"largest_effects": effects(model, row)}


def saved_values(found: dict, moment: str) -> dict[str, float]:
    """Return the values of the model of one moment in a saved answer of this part, by kind."""
    return models.kinds(found["chance"], found["rank"])


def record(saved: dict[str, dict], event: dict) -> dict | None:
    """Return the confidence of an event for its record: the answer of the newest moment with
    an answer. `saved` has the answer file of each moment of the alert that started it."""
    for moment in reversed(alert_moments.MOMENTS):
        found = models.saved_answer(saved.get(moment, {}), NAME)
        if found:
            near = {"near_earlier": saved[moment]["near_earlier"]}
            return found | {"model_moment_h": moment} | near
    return None


def can_get(rows: list[dict], value: np.ndarray, yes: np.ndarray) -> dict:
    """Return the time, the value and the outcome of the alerts of some rows that can get a
    percentage: the factor of a later alert reads them."""
    keep = with_percentage(rows)
    time = np.array([row["at"] for row in rows], dtype=float)[keep]
    return {"time": time, "value": value[keep], "large": yes[keep]}


def percentages(of: dict[int, dict], year: int) -> np.ndarray:
    """Return the percentage of each alert of one year that can get one: its value with the
    factor of the outcomes that were known at its time. The known outcomes are those of the
    year and of the year before it, for the alerts of the same group, with the values that
    those alerts had."""
    older = [of[one] for one in (year - 1, year) if one in of]
    known = {name: np.concatenate([one[name] for one in older]) for name in older[0]}
    return recalibrate(of[year]["value"], factors(of[year]["time"], known))


def live_values(rows_of: dict[int, list[dict]], fitted: dict[int, dict], moment: str) -> dict:
    """Return the values of one model that the table of scores has beside those of the model:
    for each of the two groups, and for each year, the percentages and their outcomes.
    `fitted` has the fitted part that scores each year."""
    found = {}
    for name, question in ((PERCENTAGE, asked), (LIVE, asked_live)):
        of = {}
        for year, rows in rows_of.items():
            own = question(rows, moment)
            of[year] = can_get(own, values(fitted[year], own, moment), outcomes(own, moment))
        found[name] = {year: (percentages(of, year), of[year]["large"]) for year in of}
    return found


def effects(model: dict, row: dict) -> list[dict]:
    """Return the three inputs of a row with the largest effect on its value: the weight of an
    input, times its distance from the mean of the rows of the fit."""
    inputs = models.table([row], tuple(model["inputs"]))[0]
    found = (inputs - np.array(model["mean"])) / np.array(model["spread"])
    found = found * np.array(model["weights"])
    largest = np.argsort(-np.abs(found))[:3]
    return [{"input": model["inputs"][i], "effect": round(float(found[i]), 2)} for i in largest]
