"""The answer of the growth risk for one alert: the factor, the recalibration and the limits.

The evaluation fits the models and scores them on recorded years (`evaluation/risk.py`). A live
alert gets its answer from the saved models (`risk_live.py`). The two use the functions of this
module: thus an alert of today gets its factor and its sequence of limits from the same code as
an alert of a test. `inputs/alert_inputs.py` makes the inputs of the two. This module imports no
module of the evaluation. `docs/method.md` section 11.24 gives the rules.
"""

import numpy as np

from chispa import confidence, config

DAY_S = 86_400
# The decimals of a value in a saved file: an input of an answer, and a value of the reference.
DIGITS = 6


def key(moment: str, limit_ha: float) -> str:
    """Return the name of the model of one moment and one limit."""
    return f"{moment}h_{limit_ha:g}ha"


def factors(times: np.ndarray, past: dict[str, np.ndarray]) -> np.ndarray:
    """Return the factor of each alert from the known outcomes of the alerts before it.

    `past` has the time, the value and the label of the older alerts. An outcome is known if
    its alert is older than the delay, and it counts if it is in the window. The factor is the
    large alerts that came, divided by those that the values expected. The prior is added to
    the two: with few known outcomes, the factor stays near 1.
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


def recalibrate(values: np.ndarray, factor: np.ndarray) -> np.ndarray:
    """Return the values with their odds multiplied by the factor."""
    return values * factor / (1 - values + values * factor)


def in_sequence(values: list[np.ndarray]) -> list[np.ndarray]:
    """Return the value of each alert for each limit, with no value above that of a smaller limit.

    `values` has the smallest limit first. A fire of a larger limit is also a fire of each
    smaller limit: an alert with a wrong sequence gets the smaller of the two values.
    """
    found = [values[0]]
    for value in values[1:]:
        found.append(np.minimum(found[-1], value))
    return found


def limits(saved: dict, values: dict[str, float], moment: str, at_s: float) -> list[dict]:
    """Return, for each limit of hectares, the chance, the rank and the factor of one alert.

    `saved` has the models and, for each model, the known outcomes of the older alerts as
    arrays. The chance is the value of the model after the recalibration, with no value above
    that of a smaller limit. The rank is the share of the alerts that gave the weights with a
    smaller value before the recalibration. A limit with a rank only has no chance (`config.py`).
    """
    names = [key(moment, limit) for limit in config.RISK_CLASS_LIMITS_HA]
    before, factor = [], []
    for name in names:
        model = saved["models"][name]
        row = np.array([[values[one] for one in model["inputs"]]])
        before.append(confidence.probability(model, row))
        factor.append(factors(np.array([at_s]), saved["past"][name]))
    pairs = zip(before, factor, strict=True)
    after = in_sequence([recalibrate(value, by) for value, by in pairs])
    found = []
    for place, limit in enumerate(config.RISK_CLASS_LIMITS_HA):
        reference = saved["models"][names[place]]["reference"]
        # The reference has its values with the decimals of a saved file: so has the value here.
        smaller = float(np.searchsorted(reference, round(float(before[place][0]), DIGITS)))
        rank_only = (moment, limit) in config.RISK_RANK_ONLY
        found.append(
            {
                "limit_ha": limit,
                "chance": None if rank_only else round(float(after[place][0]), 4),
                "not_tested": (moment, limit) in config.RISK_NOT_TESTED,
                "rank": round(smaller / len(reference), 3),
                "factor": round(float(factor[place][0]), 4),
            }
        )
    return found
