"""The answer of the growth risk for one alert: the factor, the recalibration and the limits.

The evaluation fits the models and scores them on recorded years (`evaluation/risk.py`). A live
alert gets its answer from the saved models (`risk_live.py`). The two use the functions of this
module: thus an alert of today gets its factor and its sequence of limits from the same code as
an alert of a test. `inputs/alert_inputs.py` makes the inputs of the two. This module imports no
module of the evaluation. `docs/method.md` section 11.24 gives the rules.
"""

import numpy as np

from chispa import confidence, config
from chispa.parts.confidence import factors, recalibrate

DAY_S = 86_400
# The decimals of a value in a saved file: an input of an answer, and a value of the reference.
DIGITS = 6


def key(moment: str, limit_ha: float) -> str:
    """Return the name of the model of one moment and one limit."""
    return f"{moment}h_{limit_ha:g}ha"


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
