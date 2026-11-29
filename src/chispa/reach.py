"""The values of the chance that a fire comes to an asset, and the saved trees.

The evaluation (`evaluation/reach_rows.py`) and the live answer (`reach_live.py`) use the
functions of this module: an alert of today gets its values from the same code as an alert of a
recorded year. The facts of an alert for each group of assets come from
`inputs/alert_assets.py`. This module gives the trees their inputs from those facts, and it
saves and loads the trees of the live answer. It imports no module of the evaluation.
`docs/method.md` sections 11.36 to 11.38 give the rules.
"""

import os
import pickle

import numpy as np
import sklearn

from chispa import config
from chispa.config_hash import config_hash


def asset_inputs(facts: dict[str, dict], group: str) -> dict[str, float]:
    """Return the two inputs of a group for one alert (rule 5): the distance and the cells near.

    `facts` is the answer of `alert_assets.facts`. The names and the decimals are those that
    the saved trees learned from: the count of cells is a number of 32 bits there.
    """
    cells = np.float32(facts[group]["cells"])
    return {
        f"{group}_km_log": float(np.log1p(facts[group]["km"])),
        f"{group}_cells_log": float(np.log1p(cells)),
    }


def tree_values(trees: dict[int, object], table: np.ndarray) -> dict[int, np.ndarray]:
    """Return the value of the trees of one group for each number of hours.

    A value for more hours is not smaller than the value for fewer hours (rule 9).
    """
    found, larger = {}, np.zeros(len(table))
    for hours in config.REACH_HOURS:
        larger = found[hours] = np.maximum(larger, trees[hours].predict_proba(table)[:, 1])
    return found


def models_mark() -> str:
    """Return the mark of saved trees: the configuration and the version of scikit-learn."""
    return f"{config_hash()}-{sklearn.__version__}"


def save_models(saved: dict) -> None:
    """Save the trees of the live answer, with the mark of now."""
    path = config.REACH_MODELS_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    # An update can load the file at the moment of a save: the name changes last. Two updates
    # can make the file at one time: each has its own part.
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    part.write_bytes(pickle.dumps(saved | {"mark": models_mark()}))
    part.replace(path)


def load_models() -> dict | None:
    """Return the saved trees. None: no file, or a file of other settings.

    `chispa update` makes the file (`reach_save.py`): some minutes.
    """
    path = config.REACH_MODELS_PATH
    if not path.exists():
        return None
    saved = pickle.loads(path.read_bytes())
    return saved if saved.get("mark") == models_mark() else None
