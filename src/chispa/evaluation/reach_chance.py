"""The chance that a fire comes to an asset if the alert is a fire: the model and its baselines.

The confidence says if an alert is a fire (section 11.15). This model only adds "and it comes to
the group": gradient-boosted trees that learn from the alerts with a mapped fire, with the inputs
that a place and a time have before a detection. Thus it can be known at the first detection.
For each group and number of hours it gives a chance, and two baselines give a value. The values
of a year come from the other years. `reach_run.py` scores them. `docs/method.md` section 11.37.
"""

import numpy as np

from chispa import confidence, config
from chispa.evaluation.confidence import as_table
from chispa.evaluation.reach_rows import FIRST
from chispa.evaluation.risk import model_names
from chispa.forecast_model import fit_trees
from chispa.inputs import alert_inputs
from chispa.inputs.alert_layers import BURNED, WEATHER_LATE

MODEL = "if_fire"  # The name of the model in the tables: the chance if the alert is a fire.
BASELINES = ("distance", "growth_risk")
Question = tuple[str, int]  # A group of assets and a number of hours.
# The inputs of the model (rule 5): what a place and a time have before a detection.
PLACE = (*(f"on_{cover}" for cover in alert_inputs.COVERS), "people_log", "protected_km_log")
PLACE += ("indigenous_km_log", "season_sin", "season_cos", "hour_sin", "hour_cos")
PLACE += (*WEATHER_LATE, *BURNED)


def place_names(group: str) -> tuple[str, ...]:
    """Return the inputs of the model for one group: those of the place and the time, and the
    distance to the group and the cells of the group near."""
    return PLACE + (f"{group}_km_log", f"{group}_cells_log")


def year_values(training: list[dict], scored: list[dict]) -> dict[Question, dict]:
    """Return, for each question, the answers of the scored rows and the value of the model and
    of each baseline. A row at a group is not a row of its questions."""
    growth = growth_chance(training, scored)
    found = {}
    for group in config.REACH_GROUPS:
        keep = np.array([not row["at_group"][group] for row in scored], dtype=bool)
        rows = [row for row, kept in zip(scored, keep, strict=True) if kept]
        learn = [row for row in training if not row["at_group"][group]]
        found |= group_values(group, learn, rows, growth[keep])
    return found


def growth_chance(training: list[dict], scored: list[dict]) -> np.ndarray:
    """Return the baseline of the growth risk for the scored rows: the chance of a fire of
    `REACH_BASELINE_HA` or more, from the logistic regression of the growth risk (section 11.21)
    that learns from the training rows."""
    names = model_names(FIRST)
    table, _ = as_table(training, names)
    large = np.array([row["size_ha"] >= config.REACH_BASELINE_HA for row in training]) * 1.0
    values = as_table(scored, names)[0].reshape(len(scored), len(names))
    return confidence.probability(confidence.fit(table, large, names), values)


def group_values(group: str, learn: list[dict], rows: list[dict], growth: np.ndarray) -> dict:
    """Return the answers and the values of each question of one group.

    The model learns only from the training rows with a mapped fire. A chance for more hours is
    not smaller than the chance for fewer hours (rule 9).
    """
    names = place_names(group)
    fire = [row for row in learn if row["size_ha"] > 0]
    table = as_table(fire, names)[0].reshape(len(fire), len(names))
    scored = as_table(rows, names)[0].reshape(len(rows), len(names))
    learned = np.array([row["hours"][group] for row in fire])
    years = np.array([row["year"] for row in fire])
    hours = np.array([row["hours"][group] for row in rows])
    baselines = {"distance": -np.array([row["km"][group] for row in rows]), "growth_risk": growth}
    mapped = np.array([row["size_ha"] > 0 for row in rows], dtype=bool)
    found, larger = {}, np.zeros(len(rows))
    for limit_h in config.REACH_HOURS:
        larger = np.maximum(larger, if_fire(table, scored, (learned <= limit_h) * 1.0, years))
        found[(group, limit_h)] = {"hours": hours, "yes": hours <= limit_h, "fire": mapped}
        found[(group, limit_h)]["values"] = {MODEL: larger} | baselines
    return found


def if_fire(table: np.ndarray, scored: np.ndarray, label: np.ndarray, years: np.ndarray):
    """Return the chance of the model for the scored rows of one question.

    `table` has the inputs of the training rows with a mapped fire, and `label` their answers.
    With one answer in the training rows, the model can only give that answer.
    """
    if not 0 < label.sum() < len(label):
        return np.full(len(scored), label.mean() if len(label) else 0.0)
    trees = fit_trees(table, label, years)
    return trees.predict_proba(scored)[:, 1] if len(scored) else np.zeros(0)
