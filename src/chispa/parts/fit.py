"""What the parts share: the two kinds of model, the table of some rows, and the model files.

The logistic regression has one weight for each input, thus a person can read why a value is
high or low. The gradient-boosted trees are for a question where the inputs act together. A
fitted part is one file in `data/models`: JSON, or a pickle file for trees. The file has a mark
of the question of its part: the names of its inputs, its condition, its outcome, the years of
its fit and the values of `config.py` that it reads. A live answer uses a file only if its mark
is that of the question of now. Thus a change of one part makes only its own file old.
"""

import hashlib
import json
import os
import pickle
from pathlib import Path

import numpy as np
from scipy import optimize
from sklearn.ensemble import HistGradientBoostingClassifier

from chispa import config

# The name of each moment of an alert in a table, and in the event record.
MOMENT_NAMES = {"0": "30 minutes", "24": "24 hours"}
RECORD_MOMENTS = {"0": "at_30_minutes", "24": "at_24_hours"}
# Two baselines that more than one part has: the name of a value in the table of scores, with
# the field of a row that has it. The second is the persistence rule: a fire with no measured
# advance in the newest step does not grow.
DETECTIONS = {"number of detections": "detections_log"}
ADVANCE = {"advance of the newest step": "advance_m"}
# The kinds of the answer of a model: the table `scores` gives the kind of each (`ANSWERS`).
PERCENTAGE, RANK = "a percentage", "a rank"
# The decimals of a value in a saved file: a value of the reference of a rank.
DIGITS = 6


def kinds(chance: float | None, rank: float | None) -> dict[str, float]:
    """Return the values that a saved answer has for one model, by their kind. A score reads
    the chances and the ranks apart: an answer can have a rank and no chance."""
    found = {PERCENTAGE: chance, RANK: rank}
    return {kind: value for kind, value in found.items() if value is not None}


def saved_answer(one: dict, name: str) -> dict | None:
    """Return the answer of one part in a saved answer file, with the times of the file. None:
    the file has no row, the question of the part is not for the row, or the part had no saved
    file."""
    found = one.get("parts", {}).get(name)
    if found is None or "no_answer" in found:
        return None
    return found | {"moment_at": one["moment_at"], "made_at": one["made_at"]}


def each_moment(saved: dict[str, dict], name: str) -> dict | None:
    """Return the answer of one part at each moment with an answer, for the event record.
    `saved` has the answer file of each moment. None: no moment has an answer of the part."""
    of = {RECORD_MOMENTS[moment]: saved_answer(one, name) for moment, one in saved.items()}
    return {moment: found for moment, found in of.items() if found} or None


def mean_auc(rows: list[dict]) -> float | None:
    """Return the mean AUC of the rows of a table of scores that have one: a year with one
    answer only has none."""
    found = [row["auc"] for row in rows if row["auc"] is not None]
    return float(np.mean(found)) if found else None


def table(rows: list[dict], names: tuple[str, ...]) -> np.ndarray:
    """Return the inputs of some rows as an array: one row for each, one column for each name.

    A row of the pool has each input as a field. A row of an alert of now has them in the field
    `inputs` (`alert_inputs.row`).
    """
    values = [[row.get("inputs", row)[name] for name in names] for row in rows]
    return np.array(values, dtype=float).reshape(len(rows), len(names))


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
        slope[1:] += 2 * config.LOGISTIC_PENALTY * weights[1:]
        return errors.mean() + config.LOGISTIC_PENALTY * (weights[1:] ** 2).sum(), slope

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


def _trees(leaves: int, number: int) -> HistGradientBoostingClassifier:
    return HistGradientBoostingClassifier(
        learning_rate=config.TREES_RATE,
        max_iter=number,
        max_leaf_nodes=leaves,
        min_samples_leaf=config.TREES_MIN_LEAF,
        l2_regularization=config.TREES_PENALTY,
        early_stopping=False,
        random_state=0,
    )


def trees(inputs: np.ndarray, yes: np.ndarray, years: np.ndarray) -> HistGradientBoostingClassifier:
    """Return the trees of one question.

    One training year gives the number of trees and of leaves: the year with the second-largest
    number of rows. The first fits do not read it. The last fit reads each training year.
    """
    values, counts = np.unique(years, return_counts=True)
    hold = years == values[np.argsort(counts)[-2]]
    best = (np.inf, 0, 0)
    for leaves in config.TREES_LEAVES:
        model = _trees(leaves, config.TREES_MAX).fit(inputs[~hold], yes[~hold])
        for number, chance in enumerate(model.staged_predict_proba(inputs[hold]), start=1):
            limited = np.clip(chance[:, 1], 1e-6, 1 - 1e-6)
            loss = -np.mean(yes[hold] * np.log(limited) + (1 - yes[hold]) * np.log(1 - limited))
            best = min(best, (float(loss), leaves, number))
    return _trees(best[1], best[2]).fit(inputs, yes)


def rank(model: dict, value: float) -> float:
    """Return the rank of a value: the share of the rows of the fit with a smaller value. It
    is a rank, not a probability."""
    reference = model["reference"]
    # The reference has its values with the decimals of a saved file: so has the value here.
    return round(float(np.searchsorted(reference, round(float(value), DIGITS))) / len(reference), 3)


def mark(question: dict) -> str:
    """Return the mark of the question of a part: a short hash of its text."""
    return hashlib.sha256(json.dumps(question, sort_keys=True).encode()).hexdigest()[:12]


def path_of(name: str, binary: bool = False) -> Path:
    """Return the file of the fitted part with a name: JSON, or a pickle file for trees."""
    return config.MODELS_DIR / f"{name}.{'pkl' if binary else 'json'}"


def save(name: str, fitted: dict, question: dict, binary: bool = False) -> Path:
    """Save a fitted part as one file, with its question and the mark of that question.
    `binary`: the part has trees, and its file is a pickle file."""
    path = path_of(name, binary)
    path.parent.mkdir(parents=True, exist_ok=True)
    whole = fitted | {"question": question, "mark": mark(question)}
    # A live pass can load the file at the moment of a save: the name changes last.
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    part.write_bytes(pickle.dumps(whole) if binary else json.dumps(whole).encode())
    part.replace(path)
    return path


def load(name: str, question: dict, binary: bool = False) -> dict | None:
    """Return a fitted part. None: it has no file, or its file is of a different question:
    run `chispa fit` then."""
    path = path_of(name, binary)
    if not path.exists():
        return None
    saved = pickle.loads(path.read_bytes()) if binary else json.loads(path.read_text())
    return saved if saved.get("mark") == mark(question) else None
