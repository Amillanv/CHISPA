"""What the parts share: the logistic regression, the table of some rows, and the model files.

The logistic regression has one weight for each input, thus a person can read why a value is
high or low. A fitted part is one JSON file in `data/models`. The file has a mark of the
question of its part: the names of its inputs, its condition, its outcome, the years of its fit
and the values of `config.py` that it reads. A live answer uses a file only if its mark is that
of the question of now. Thus a change of one part makes only its own file old.
"""

import hashlib
import json
import os
from pathlib import Path

import numpy as np
from scipy import optimize

from chispa import config


def table(rows: list[dict], names: tuple[str, ...]) -> np.ndarray:
    """Return the inputs of some rows as an array: one row for each, one column for each name.

    A row of the pool has each input as a field. A row of an alert of now has them in the field
    `inputs` (`alert_inputs.row`).
    """
    return np.array([[row.get("inputs", row)[name] for name in names] for row in rows], dtype=float)


def logistic(inputs: np.ndarray, yes: np.ndarray, names: tuple[str, ...]) -> dict:
    """Return a model from one row of inputs for each unit and the outcome of each unit.

    Each input gets the mean 0 and the spread 1 first. Thus the weights are comparable.
    The penalty in `config.py` keeps the weights small. `base_rate` is the share of these units
    with the outcome: the probability that a person can give with no model.
    """
    mean, spread = inputs.mean(axis=0), inputs.std(axis=0)
    spread[spread == 0] = 1.0
    scaled = (inputs - mean) / spread

    def loss(weights: np.ndarray) -> tuple[float, np.ndarray]:
        score = weights[0] + scaled @ weights[1:]
        chance = 1 / (1 + np.exp(-score))
        errors = np.logaddexp(0, score) - yes * score
        slope = np.concatenate([[np.mean(chance - yes)], scaled.T @ (chance - yes) / len(yes)])
        slope[1:] += 2 * config.CONFIDENCE_PENALTY * weights[1:]
        return errors.mean() + config.CONFIDENCE_PENALTY * (weights[1:] ** 2).sum(), slope

    best = optimize.minimize(loss, np.zeros(len(names) + 1), jac=True, method="L-BFGS-B")
    return {
        "inputs": list(names),
        "mean": mean.tolist(),
        "spread": spread.tolist(),
        "start": float(best.x[0]),
        "base_rate": float(yes.mean()),
        "weights": best.x[1:].tolist(),
    }


def probability(model: dict, inputs: np.ndarray) -> np.ndarray:
    """Return the probability of the outcome for each row of inputs."""
    scaled = (inputs - np.array(model["mean"])) / np.array(model["spread"])
    return 1 / (1 + np.exp(-(model["start"] + scaled @ np.array(model["weights"]))))


def mark(question: dict) -> str:
    """Return the mark of the question of a part: a short hash of its text."""
    return hashlib.sha256(json.dumps(question, sort_keys=True).encode()).hexdigest()[:12]


def path_of(name: str) -> Path:
    """Return the file of the fitted part with a name."""
    return config.MODELS_DIR / f"{name}.json"


def save(name: str, fitted: dict, question: dict) -> Path:
    """Save a fitted part as one file, with its question and the mark of that question."""
    path = path_of(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    # A live pass can load the file at the moment of a save: the name changes last.
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    part.write_text(json.dumps(fitted | {"question": question, "mark": mark(question)}))
    part.replace(path)
    return path


def load(name: str, question: dict) -> dict | None:
    """Return a fitted part. None: it has no file, or its file is of a different question:
    run `chispa fit` then."""
    path = path_of(name)
    if not path.exists():
        return None
    saved = json.loads(path.read_text())
    return saved if saved.get("mark") == mark(question) else None
