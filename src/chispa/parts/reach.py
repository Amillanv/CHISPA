"""The reach of a fire, if the alert is a fire: the chance that it comes to a group of assets.

The question (`docs/method.md` section 7.4): for an alert at 30 minutes after its first
detection, with a new fire of 10 hectares or more and not at a group of assets, what is the
chance that a VIIRS pixel of its fire is in the zone of the group in a number of hours? The
confidence says if the alert has a new fire (`confidence.py`), and this part does not put that
question into its answer. The model is gradient-boosted trees for each group and each number of
hours. Its inputs are what a place and a time have before a detection, with the distance to
the zone of the group and the cells of the group near the alert: thus the first detection has
them. A yes is a pixel in the zone. It does not say that an asset burned.
"""

import numpy as np
import sklearn

from chispa import config
from chispa.inputs import alert_inputs, alert_moments
from chispa.inputs.alert_layers import BURNED, WEATHER_LATE
from chispa.parts import confidence
from chispa.parts import fit as models

NAME = "reach"
FIELD = "reach"  # The field of the event record with the answer of this part.
TREES = True  # The file of this part is a pickle file.
# The rows of a question with the answer yes before the moment: the model learns from them,
# and they are not scored. The table of scores has their number in this column.
COLUMNS = ("yes_before_moment",)
DISTANCE = "distance to the zone"  # The name of the baseline in the table of scores.
CONDITION = "the alert has a new fire of the minimum area or more, and it is not at the group"
OUTCOME = "a VIIRS pixel of its fire is in the zone of the group in the number of hours"
MOMENT = alert_moments.MOMENTS[0]
AT_GROUP = "the alert is at the group"  # Why a group has no rank for an alert.
# The inputs of a place and a time, before a detection.
PLACE = (*(f"on_{cover}" for cover in alert_inputs.COVERS), "people_log", "protected_km_log")
PLACE += ("indigenous_km_log", "season_sin", "season_cos", "hour_sin", "hour_cos")
PLACE += (*WEATHER_LATE, *BURNED)
# The values of `config.py` that the fit reads.
CONFIG = ("EVAL_MIN_FIRE_HA", "REACH_GROUPS", "REACH_HOURS", "REACH_ZONE_CELLS")
CONFIG += ("REACH_COUNT_CELLS", "TREES_LEAVES", "TREES_MAX", "TREES_RATE")
CONFIG += ("TREES_MIN_LEAF", "TREES_PENALTY", "POOL_FIT_YEARS")


def keys() -> list[tuple[str, int]]:
    """Return the group of assets and the number of hours of each model."""
    return [(group, hours) for group in config.REACH_GROUPS for hours in config.REACH_HOURS]


def name_of(key: tuple[str, int]) -> str:
    """Return the name of the model of one group and one number of hours in a saved file."""
    return f"{key[0]}_{key[1]}h"


def label(key: tuple[str, int]) -> str:
    """Return the name of a model in a table."""
    return f"{key[0]}, {key[1]} hours"


def names(group: str) -> tuple[str, ...]:
    """Return the names of the inputs of the models of one group."""
    return PLACE + (f"{group}_zone_km_log", f"{group}_cells_near_log")


def question() -> dict:
    """Return the question of this part as data: the mark of a fitted file comes from it."""
    inputs = {group: names(group) for group in config.REACH_GROUPS}
    values = {name: getattr(config, name) for name in CONFIG} | {"sklearn": sklearn.__version__}
    asked = {"unit": "alert", "condition": CONDITION, "outcome": OUTCOME, "inputs": inputs}
    return {"part": NAME} | asked | {"config": values}


def learns(rows: list[dict], group: str) -> list[dict]:
    """Return the rows that the models of one group learn from: an alert at the first moment
    with a new fire, not at the group, and with an outcome."""
    least = config.EVAL_MIN_FIRE_HA
    return [
        row
        for row in rows
        if row["moment_h"] == MOMENT
        and not row["known"]
        and row["size_ha"] >= least
        and not row[f"at_{group}"]
        and row[f"hours_{group}"] is not None
    ]


def asked(rows: list[dict], key: tuple[str, int]) -> list[dict]:
    """Return the rows that one question is for: the rows that its model learns from, with no
    pixel of the fire in the zone before the moment. For such a pixel the answer is known."""
    return [row for row in learns(rows, key[0]) if row[f"hours_{key[0]}"] >= 0]


def yes_before(rows: list[dict], key: tuple[str, int]) -> int:
    """Return the number of rows with a pixel of the fire in the zone before the moment. The
    models learn from them, and no question is for them: their answer is known."""
    return sum(row[f"hours_{key[0]}"] < 0 for row in learns(rows, key[0]))


def columns(rows: list[dict], key: tuple[str, int]) -> dict[str, int]:
    """Return the columns that only this part has in the table of scores, for one question."""
    return {"yes_before_moment": yes_before(rows, key)}


def outcomes(rows: list[dict], key: tuple[str, int]) -> np.ndarray:
    """Return the outcome of each row: 1 for a pixel in the zone in the number of hours."""
    return np.array([row[f"hours_{key[0]}"] <= key[1] for row in rows], dtype=float)


def baselines(key: tuple[str, int]) -> dict:
    """Return the baseline of one question: the distance to the zone of its group, as the
    function that gives its values."""
    return {DISTANCE: lambda fitted, rows: distance_values(key[0], rows)}


def kind(of: dict[str, list[dict]], one: dict) -> str:
    """Return the kind of the answer of one question (`docs/method.md` section 11.37): a rank
    only with enough answers yes, and only if the model puts the fires that come to the group
    in a better sequence than the distance alone, in the mean and in enough years. `of` has
    the rows of the table for each value of the question, one for each year of the fit, and
    `one` has their sums."""
    # The rows with the answer yes of a question: those before the moment also (section 11.37).
    if one["yes"] + one["yes_before_moment"] < config.REACH_MIN_YES:
        return f"no rank: fewer than {config.REACH_MIN_YES} answers yes"
    above = sum(
        a["auc"] is not None and b["auc"] is not None and a["auc"] > b["auc"]
        for a, b in zip(of["model"], of[DISTANCE], strict=True)
    )
    better = models.mean_auc(of["model"]) > models.mean_auc(of[DISTANCE])
    if better and above >= config.REACH_MIN_YEARS:
        return "a rank"
    return "no rank: the distance alone does as well"


def _model(inputs: np.ndarray, yes: np.ndarray, years: np.ndarray, group: str) -> dict:
    """Return the model of one question. With one answer in its rows, a model can only give
    that answer: it has a constant and no trees."""
    rate = float(yes.mean()) if len(yes) else 0.0
    one_answer = not 0 < yes.sum() < len(yes)
    trees = None if one_answer else models.trees(inputs, yes, years)
    return {"inputs": list(names(group)), "trees": trees, "base_rate": rate}


def fit(rows: list[dict]) -> dict:
    """Return the fitted part from some rows of the pool: one model for each group and number
    of hours, each with the values of its rows in sequence. A new value gets its rank from them."""
    fitted = {"models": {}}
    for group in config.REACH_GROUPS:
        learn = learns(rows, group)
        inputs = models.table(learn, names(group))
        hours = np.array([row[f"hours_{group}"] for row in learn], dtype=float)
        years = np.array([row["year"] for row in learn])
        for limit in config.REACH_HOURS:
            yes = (hours <= limit) * 1.0
            fitted["models"][name_of((group, limit))] = _model(inputs, yes, years, group)
        for limit in config.REACH_HOURS:
            found = np.sort(values(fitted, learn, (group, limit)).round(confidence.DIGITS))
            fitted["models"][name_of((group, limit))]["reference"] = found.tolist()
    return fitted


def values(fitted: dict, rows: list[dict], key: tuple[str, int]) -> np.ndarray:
    """Return the value of one question for each row. A value for more hours is not smaller
    than the value for fewer hours: a fire that comes in 12 hours also comes in 24 hours."""
    group, limit = key
    inputs, larger = models.table(rows, names(group)), np.zeros(len(rows))
    for hours in config.REACH_HOURS:
        if hours > limit or not len(rows):
            break
        model = fitted["models"][name_of((group, hours))]
        chance = model["base_rate"] if model["trees"] is None else None
        if chance is None:
            chance = model["trees"].predict_proba(inputs)[:, 1]
        larger = np.maximum(larger, chance)
    return larger


def distance_values(group: str, rows: list[dict]) -> np.ndarray:
    """Return the value of the baseline of one group: the nearest zone gets the first place."""
    return -np.array([row.get("inputs", row)[f"{group}_zone_km_log"] for row in rows], dtype=float)


def answer(fitted: dict, row: dict, older: None = None) -> dict | None:
    """Return the answer of this part for the row of one alert, or None: the question is for
    the first moment. Each group has its facts (`alert_assets.facts`) and, for each number of
    hours with a rank in the table `scores`, the rank of its value if the alert has a new fire.
    A group that the alert is at has no rank: the alert gives that as a fact."""
    if row["moment_h"] != MOMENT:
        return None
    groups = []
    for group, facts in row["assets"].items():
        one = {"group": group, "km": round(facts["km"], 2), "at_group": facts["at_group"]}
        direction = facts["direction_deg"]
        one |= {"direction_deg": None if direction is None else round(direction)}
        one |= {"cells_near": facts["cells"], "detections_in_zone": facts["detections_in_zone"]}
        one["hours"] = [_hours(fitted, row, (group, hours), facts) for hours in config.REACH_HOURS]
        groups.append(one)
    return {"condition": CONDITION, "groups": groups}


def _hours(fitted: dict, row: dict, key: tuple[str, int], facts: dict) -> dict:
    """Return the answer of one question for one alert: its rank, or why it has none."""
    kind = fitted["answers"][name_of(key)]
    reason = None if kind == models.RANK else kind.removeprefix("no rank: ")
    reason = AT_GROUP if facts["at_group"] else reason
    found = {"hours": key[1], "rank_if_fire": None, "no_rank": reason}
    if reason is None:
        value = float(values(fitted, [row], key)[0])
        found["rank_if_fire"] = models.rank(fitted["models"][name_of(key)], value)
    return found


def saved_values(found: dict, key: tuple[str, int]) -> dict[str, float]:
    """Return the values of one question in a saved answer of this part, by kind: its rank, or
    nothing for a question with no rank."""
    group = next(one for one in found["groups"] if one["group"] == key[0])
    hours = next(one for one in group["hours"] if one["hours"] == key[1])
    return models.kinds(None, hours["rank_if_fire"])


def record(saved: dict[str, dict], event: dict) -> dict | None:
    """Return the reach of an event for its record: the answer of each moment with one."""
    return models.each_moment(saved, NAME)
