"""The growth forecast of a front: its question, the table of its inputs and its saved trees.

The question (`docs/method.md` section 7.4): for a front at its look, with the inputs of
`inputs/front_inputs.py`, what is the chance of new ground, of large growth and of a new pixel in
each sector, in 12 and in 24 hours, if GOES examines its place in that time? The model is
gradient-boosted trees for each of the three questions and each window. This module makes the
table of the inputs, and it saves and loads the trees of a live forecast with the mark of the
question, as each part does. It reads no answer: `evaluation/forecast/forecast.py` makes the rows
with the answers and the scores, and `evaluation/forecast/forecast_trees.py` fits the saved trees.
`docs/method.md` sections 11.28 and 11.29 give the rules.
"""

from pathlib import Path

import numpy as np
import sklearn

from chispa import config
from chispa.parts import fit as models

NAME = "forecast"
CONDITION = "a front of a look in the biome, with the weather before its look and a fire power"
OUTCOME = "new ground, large growth, or a new pixel in a sector, in the hours of a window"
QUESTIONS = ("new_ground", "large_growth", "sector")
# For the baselines and the tables: they are not inputs.
HELPERS = ("came_direction_deg", "wind_direction_deg", "first_look")
# The values of `config.py` that the rows of a front and the fit read: the looks and the
# fronts, the inputs, the windows of the outcome, the years and the trees. A test does a check
# that each value that the inputs of a front read is here.
CONFIG = ("PANTANAL_BOX", "LOOK_GAP", "FRONT_LINK_M", "FRONT_MIN_PIXELS", "FRONT_REACH_M")
CONFIG += ("FRONT_SECTORS", "FRONT_DAY_HOURS_UTC", "GROWTH_ADVANCE_PERCENT", "GROWTH_FLOOR_M")
CONFIG += ("COVER_GROUPS", "LANDCOVER_LAST_YEAR", "FRONT_COVER_YEARS_BEFORE")
CONFIG += ("FRONT_LAST_YEAR_FROM_MONTH", "FRONT_AHEAD_M", "FRONT_AHEAD_TURNS_DEG")
CONFIG += ("FRONT_WEATHER_DAYS", "FRONT_RAIN_DAYS", "FRONT_WIND_BLOCKS", "FRONT_WINDOWS_H")
CONFIG += ("FRONT_MASK_HOURS", "FRONT_HIDDEN_SHARE", "FRONT_LARGE_PIXELS", "FRONT_YEARS")
CONFIG += ("TREES_LEAVES", "TREES_MAX", "TREES_RATE", "TREES_MIN_LEAF", "TREES_PENALTY")


def question() -> dict:
    """Return the question of this part as data: the mark of the saved trees comes from it.

    A value of `config.py` is here as its text: a time span has no form in JSON. The names of
    the inputs are not here: the saved trees have them, and a live forecast compares them with
    the names of its own table (`answers/forecast_live.py`).
    """
    values = {name: repr(getattr(config, name)) for name in CONFIG}
    asked = {"unit": "front", "condition": CONDITION, "outcome": OUTCOME, "questions": QUESTIONS}
    return {"part": NAME} | asked | {"config": values | {"sklearn": sklearn.__version__}}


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


def save(trees_of: dict, names: dict, trees: str) -> Path:
    """Save the trees of each question with the names of their inputs, and return the file.
    `trees` is the mark of the fit: the code and the detections that made the trees
    (`evaluation/forecast/forecast_trees.py`). A forecast file has it."""
    fitted = {"models": trees_of, "names": names, "trees": trees}
    return models.save(NAME, fitted, question(), binary=True)


def load() -> dict | None:
    """Return the saved trees. None: no file, or the trees of a different question than that
    of now. `chispa forecast --trees` fits the trees and saves them: some minutes."""
    return models.load(NAME, question(), binary=True)
