"""A second fit of a logistic regression: the model of the parts of `docs/method.md` 11.39 to 11.41.

It imports no CHISPA code. The method says "a logistic regression" and gives no scale and no
penalty: this module uses the reading that the approved protocol freezes (`docs/method.md` 11.47).
Each input gets the mean 0 and the spread 1 of the training rows first (a spread of 0 stays 1).
The fit makes the mean log loss plus the penalty times the sum of the squares of the weights as
small as possible. The start value has no penalty. The code of CHISPA uses a different method of
fit (L-BFGS-B): this module uses the Newton method. The loss has one minimum, thus the two must
agree to the tolerance of the stop rules.
"""

import numpy as np


def scale(inputs: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return the mean and the spread of each input of the training rows."""
    mean, spread = inputs.mean(axis=0), inputs.std(axis=0)
    spread[spread == 0] = 1.0
    return mean, spread


def chance(score: np.ndarray) -> np.ndarray:
    """Return 1 / (1 + e^-score), with no overflow for a large score. A score that is not a
    number gives NaN, and a check reports it."""
    with np.errstate(invalid="ignore"):
        return np.exp(-np.logaddexp(0.0, -score))


def fit(inputs: np.ndarray, yes: np.ndarray, penalty: float, steps: int, stop: float) -> dict:
    """Return the model of some training rows: the mean, the spread, the start and the weights.
    The fit stops after `steps` Newton steps, or after a step with no change larger than `stop`:
    the frozen protocol gives the two."""
    mean, spread = scale(inputs)
    rows = np.column_stack([np.ones(len(yes)), (inputs - mean) / spread])
    ridge = np.full(rows.shape[1], 2.0 * penalty)
    ridge[0] = 0.0
    weights = np.zeros(rows.shape[1])
    for _ in range(steps):
        found = chance(rows @ weights)
        slope = rows.T @ (found - yes) / len(yes) + ridge * weights
        curve = (rows.T * (found * (1 - found))) @ rows / len(yes) + np.diag(ridge)
        step = np.linalg.solve(curve, slope)
        weights -= step
        if np.abs(step).max() < stop:
            break
    return {
        "mean": mean.tolist(),
        "spread": spread.tolist(),
        "start": float(weights[0]),
        "weights": weights[1:].tolist(),
        "base_rate": float(np.mean(yes)) if len(yes) else None,
    }


def probability(model: dict, inputs: np.ndarray) -> np.ndarray:
    """Return the probability of the outcome for each row of inputs."""
    scaled = (inputs - np.array(model["mean"])) / np.array(model["spread"])
    return chance(model["start"] + scaled @ np.array(model["weights"]))
