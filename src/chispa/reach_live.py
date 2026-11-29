"""The chance that the fire of an alert of now comes to an asset, from the saved trees.

The evaluation scores the chance on recorded years (`evaluation/reach_run.py`). This module
gives each new alert, at its first moment, the facts of each group of assets and, for a group with
a rank, the rank of the chance that its fire comes to the group if the alert is a fire. The
confidence says if the alert is a fire. The inputs come from the file of the growth risk of the
alert at that moment (`risk_live.py`): the two answers read the same inputs. The answer of an
alert is one JSON object in a file that does not change, and the event record reads it. This
module imports no module of the evaluation.
`docs/method.md` section 11.38 gives the rules.
"""

import json
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from chispa import config, reach, risk, risk_files, risk_live
from chispa.grid import layer_grid
from chispa.inputs import alert_assets, alert_layers, alert_moments

FIRST = "0"  # The first moment of an alert: 30 minutes after its first detection.
# The fields of the growth risk at the first moment that the answer also has.
COPIED = ("moment_at", "detections", "lat", "lon", "no_percentage")
# Why a group has no rank (section 11.37).
FEW_ANSWERS = "fewer than 100 answers yes in 2019 to 2024"
DISTANCE_ONLY = "the distance alone puts the fires in a sequence as well as the model"
AT_GROUP = "the alert is at the group"


def update(store_path: Path, raw_dir: Path, now: datetime, refresh: Callable | None) -> str:
    """Make the file of each alert with a new first moment, and return one line for `chispa update`.

    `refresh` makes the saved trees when they are absent or of other settings: it is in the
    evaluation, and this module does not import it. An alert waits for its growth risk file.
    """
    saved, note = reach.load_models(), None
    if saved is None and refresh is not None:
        try:
            note = refresh(store_path, raw_dir, now)
        except (RuntimeError, OSError, ValueError) as error:
            return f"reach: no saved trees. {error}"
        saved = reach.load_models()
    if saved is None:
        return "reach: no saved trees. The next update makes them."
    span = risk_live.read_span(sqlite3.connect(store_path), raw_dir, now)
    waiting = [one for one in risk_live.due(span, now, config.REACH_LIVE_DIR) if one[1] == FIRST]
    ready = []
    for alert, _ in waiting:
        path = risk_files.path_of(config.RISK_LIVE_DIR, FIRST, span.first[alert])
        if path.exists():
            ready.append((alert, json.loads(path.read_text())))
    # The cells come from the files of the assets: approximately 3 seconds, only for an alert.
    assets = None
    if ready:
        cells = alert_assets.group_cells(raw_dir, alert_layers.cover_year(now.year))
        assets = alert_assets.groups_of(cells, layer_grid())
    new = 0
    for answer in answers(span, ready, saved, assets):
        try:
            risk_files.save(answer, config.REACH_LIVE_DIR, datetime.now(UTC))
        except FileExistsError:  # A different update made this answer first: it stays.
            continue
        new += 1
    line = f"reach: {new} new files, {len(waiting) - len(ready)} wait for the growth risk."
    return f"{line} {note}" if note else line


def answers(
    span: alert_moments.Span, ready: list, saved: dict, assets: alert_assets.Assets | None
) -> list[dict]:
    """Return the answer of each alert from its growth risk at the first moment.

    `ready` has each alert of the span with its growth risk, and `assets` the layers of each
    group of assets. An alert with no growth risk has no answer, for the same reason.
    """
    asked = [(alert, FIRST) for alert, _ in ready]
    events = {alert: found for alert, _, found in alert_moments.events_at(span, asked)}
    lat, lon = span.detections["lat"], span.detections["lon"]
    found = []
    for alert, grown in ready:
        one = risk_live.head(alert, FIRST, span.first[alert])
        one |= {name: grown.get(name) for name in COPIED}
        reason = grown.get("no_answer")
        if reason is None and isinstance(events[alert], int):
            reason = alert_moments.PART_OF.format(events[alert])
        if reason is not None:
            found.append(one | {"no_answer": reason})
            continue
        facts = alert_assets.facts(assets, lat[events[alert]], lon[events[alert]])
        found.append(one | group_answers(saved, facts, grown["inputs"]))
    return found


def group_answers(saved: dict, facts: dict[str, dict], inputs: dict[str, float]) -> dict:
    """Return the facts of each group for one alert and, for a group with a rank that the alert
    is not at, the rank of each number of hours if the alert is a fire. The inputs also."""
    groups, added = [], {}
    for group, of_group in facts.items():
        entry = {"group": group, "km": round(of_group["km"], 2)}
        direction = of_group["direction_deg"]
        entry["direction_deg"] = None if direction is None else round(direction)
        entry["cells_near"] = of_group["cells"]
        entry["detections_in_zone"] = of_group["detections_in_zone"]
        entry["at_group"] = of_group["at_group"]
        own = reach.asset_inputs(facts, group)
        added |= {name: round(value, risk.DIGITS) for name, value in own.items()}
        entry["no_rank"], entry["ranks_if_fire"] = no_rank(group, entry["at_group"]), None
        if entry["no_rank"] is None:
            row = np.array([[(inputs | own)[name] for name in saved["names"][group]]])
            values = reach.tree_values(saved["trees"][group], row)
            entry["ranks_if_fire"] = ranks(saved, group, values)
        groups.append(entry)
    return {"groups": groups, "inputs": added, "models_made_at": saved["made_at"]}


def no_rank(group: str, at_group: bool) -> str | None:
    """Return why a group has no rank for an alert, or None: it has a rank."""
    if at_group:
        return AT_GROUP
    if group in config.REACH_RANK_GROUPS:
        return None
    return DISTANCE_ONLY if group in config.REACH_DISTANCE_GROUPS else FEW_ANSWERS


def ranks(saved: dict, group: str, values: dict[int, np.ndarray]) -> list[dict]:
    """Return, for each number of hours, the rank of the value: the share of the past alerts with
    a mapped fire that had a smaller value. It is a rank, not a percentage, and it has no test
    yet (section 11.37)."""
    found = []
    for hours, value in values.items():
        reference = saved["reference"][group][hours]
        # The reference has its values with the decimals of a saved file: so has the value here.
        smaller = float(np.searchsorted(reference, round(float(value[0]), risk.DIGITS)))
        rank = round(smaller / len(reference), 3)
        found.append({"hours": hours, "kind": "rank", "rank": rank, "not_tested": True})
    return found
