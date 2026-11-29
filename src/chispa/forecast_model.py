"""The model of the growth forecast: its questions, its inputs, its trees and the saved trees.

Gradient-boosted trees give a chance for each question of a front from the inputs of
`front_inputs.py`. This module makes the matrix of the inputs, fits the trees, and saves and
loads the trees of a live forecast. It reads no answer: `evaluation/forecast.py` makes the rows
with the answers and the scores, and `evaluation/forecast_trees.py` fits the saved trees.
Thus a live forecast loads a file, as the confidence does (`confidence.py`).
`docs/method.md` sections 11.28 and 11.29 give the rules.
"""

import hashlib
import pickle
from pathlib import Path

import numpy as np
import sklearn

from chispa import config, fronts
from chispa.config_hash import config_hash
from chispa.inputs import front_inputs
from chispa.parts.fit import trees as fit_trees

__all__ = ["fit_trees"]  # The trees are those of the parts.

QUESTIONS = ("new_ground", "large_growth", "sector")
# For the baselines and the tables: they are not inputs.
HELPERS = ("came_direction_deg", "wind_direction_deg", "first_look")


def matrix(inputs: dict, by_sector: bool) -> tuple[np.ndarray, tuple[str, ...]]:
    """Return one row of inputs for each front, or for each sector of each front, and the names."""
    front = [name for name in inputs if not name.endswith("_s") and name not in HELPERS]
    if not by_sector:
        return np.column_stack([inputs[name] for name in front]), tuple(front)
    sector = [name for name in inputs if name.endswith("_s")]
    columns = [np.repeat(inputs[name], config.FRONT_SECTORS) for name in front]
    columns += [inputs[name].ravel() for name in sector]
    return np.column_stack(columns), tuple(front + sector)


def has_inputs(inputs: dict) -> np.ndarray:
    """Return True for each front with the inputs that a row needs: the weather before its look
    on disk, and a pixel with a fire power. The trees have no row and no score for the others."""
    return ~np.isnan(inputs["past_vpd"]) & ~np.isnan(inputs["log_frp_mean"])


def inputs_mark() -> str:
    """Return a mark of what makes the inputs of a front: the configuration, the code of the
    fronts, of the inputs and of this module, and the version of scikit-learn.

    Saved trees are for the inputs of their mark. A live forecast does not use other trees.
    """
    files = (fronts.__file__, front_inputs.__file__, __file__)
    code = "".join(Path(file).read_text() for file in files)
    made_from = f"{code}{sklearn.__version__}".encode()
    return config_hash() + hashlib.sha256(made_from).hexdigest()[:12]


def save_trees(models: dict, names: dict, trees: str) -> None:
    """Save the trees of each question with their input names. `trees` is the mark of the fit."""
    saved = {"inputs": inputs_mark(), "trees": trees, "models": models, "names": names}
    path = config.FORECAST_MODELS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    # An update can load the trees at the moment of a fit. It must not read a part of the file,
    # and a fit that stops must not lose the trees that exist: the name changes last.
    part = path.with_name(path.name + ".part")
    part.write_bytes(pickle.dumps(saved))
    part.replace(path)


def load_trees() -> dict | None:
    """Return the saved trees. None: no file, or trees for other inputs than those of now.

    `chispa forecast --trees` fits the trees and saves them: some minutes.
    """
    path = config.FORECAST_MODELS_PATH
    if not path.exists():
        return None
    saved = pickle.loads(path.read_bytes())
    return saved if saved.get("inputs") == inputs_mark() else None
