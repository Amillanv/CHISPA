"""Confidence: the probability that an event will match a mapped fire.

The level rule counts passes and sensor families. At the first detection it is almost always
LOW. This module gives a probability from more facts: what the sensors saw, when, on what
ground and near what. `inputs/alert_inputs.py` makes those inputs. The model is a logistic
regression: one weight for each input, thus a person can read why a probability is high
or low.
"""

import json
from pathlib import Path

from chispa import config
from chispa.inputs.alert_inputs import COVERS, FAMILIES
from chispa.parts.fit import logistic as fit
from chispa.parts.fit import probability

__all__ = ["fit", "probability"]  # The logistic regression is that of the parts.

INPUTS = (
    "detections_log",
    "families",
    *(f"has_{family}" for family in FAMILIES),
    "has_high",
    "power_log",
    "no_power",
    "season_sin",
    "season_cos",
    "night",
    *(f"on_{cover}" for cover in COVERS),
    "people_log",
    "protected_km_log",
    "indigenous_km_log",
    "near_log",
)
LATER_INPUTS = ("extent_km_log", "has_advance")  # Only at the second moment.


def save(models: dict[str, dict], path: Path) -> None:
    """Save the models of the moments as one file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(models, indent=1))


def load(path: Path) -> dict[str, dict]:
    """Return the models of the moments."""
    if not path.exists():
        year = config.DEVELOPMENT_YEAR
        raise RuntimeError(f"There is no model. Run `chispa confidence --year {year}` first.")
    return json.loads(path.read_text())
