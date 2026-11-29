"""The chance that the fire of an alert of now comes to an asset, from the saved trees.

The evaluation scores the chance on recorded years (`evaluation/reach_choice.py`). This module
gives each new alert, at its first moment, the facts of each group of assets and, for each
question with a model, the rank of the value of the trees. The inputs of the growth risk come
from the file of the growth risk of the alert at that moment (`risk_live.py`): the two answers
read the same inputs. The answer of an alert is one JSON object in a file that does not change,
and the event record reads it. This module imports no module of the evaluation.
`docs/method.md` section 11.38 gives the rules.
"""

import json
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

import numpy as np

from chispa import config, reach, risk, risk_files, risk_live
from chispa.grid import pantanal_grid
from chispa.sources import border
from chispa.store import to_text

FIRST = "0"  # The first moment of an alert: 30 minutes after its first detection.
# The fields of the growth risk at the first moment that the answer also has.
COPIED = ("moment_at", "detections", "lat", "lon", "no_percentage")
LAT_LON = ("lat", "lon")
FEW_ANSWERS = "fewer than 100 answers yes in 2019 to 2024"
AT_GROUP = "the alert is at the group"
NOT_TESTED = {"not_tested": True}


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
    store = sqlite3.connect(store_path)
    waiting = [one for one in risk_live.due(store, now, config.REACH_LIVE_DIR) if one[1] == FIRST]
    ready = []
    for one in waiting:
        path = risk_files.path_of(config.RISK_LIVE_DIR, FIRST, one[2])
        if path.exists():
            ready.append((one, json.loads(path.read_text())))
    # The cells come from the files of the assets: approximately 3 seconds, only for an alert.
    cells = reach.group_cells(raw_dir, now.year) if ready else {}
    new = 0
    for answer in answers(store, raw_dir, ready, saved, cells):
        try:
            risk_files.save(answer, config.REACH_LIVE_DIR, datetime.now(UTC))
        except FileExistsError:  # A different update made this answer first: it stays.
            continue
        new += 1
    line = f"reach: {new} new files, {len(waiting) - len(ready)} wait for the growth risk."
    return f"{line} {note}" if note else line


def answers(
    store: sqlite3.Connection, raw_dir: Path, ready: list, saved: dict, cells: dict
) -> list[dict]:
    """Return the answer of each alert from its growth risk at the first moment.

    `ready` has (alert, moment, first detection) and the growth risk of the alert, and `cells`
    the cells of each group. An alert with no growth risk has no answer, for the same reason.
    The facts of all alerts come in one step.
    """
    rings = border.read_rings(raw_dir / "border" / "pantanal.geojson")
    in_biome = partial(border.contains, rings, pantanal_grid())
    found, asked = [], []
    for (alert, _, first), grown in ready:
        one = head(alert, first) | {name: grown.get(name) for name in COPIED}
        found_at = grown.get("no_answer")
        if found_at is None:
            moment = datetime.fromisoformat(grown["moment_at"])
            found_at = risk_live.event_at(store, alert, moment, in_biome)
        if isinstance(found_at, str):
            found.append(one | {"no_answer": found_at})
        else:
            asked.append((one, found_at, grown["inputs"]))
    if asked:
        places = tuple(np.array([event[name].mean() for _, event, _ in asked]) for name in LAT_LON)
        own = [(event["lat"], event["lon"]) for _, event, _ in asked]
        facts = reach.place_facts(cells, places, own)
        for index, (one, _, inputs) in enumerate(asked):
            found.append(one | group_answers(saved, facts, index, inputs))
    return found


def head(alert: int, first: risk_files.First) -> dict:
    """Return the fields that name the alert and its first detection."""
    times = (datetime.fromtimestamp(time, UTC) for time in first[:2])
    available, observed = (to_text(time) for time in times)
    return {"alert": alert, "moment_h": FIRST, "first_available_at": available} | {
        "first_observed_at": observed,
        "first_lat": first[2],
        "first_lon": first[3],
    }


def group_answers(saved: dict, facts: dict, index: int, inputs: dict[str, float]) -> dict:
    """Return the facts of each group for one alert and, for a group with trees that the alert
    is not at, the rank of the value of each number of hours. The inputs of the groups also."""
    groups, added = [], {}
    for group, of_group in facts.items():
        km, direction = float(of_group["km"][index]), float(of_group["direction_deg"][index])
        entry = {"group": group, "km": round(km, 2)}
        entry["direction_deg"] = None if np.isnan(direction) else round(direction)
        entry["cells_near"] = int(of_group["cells"][index])
        entry["detections_in_zone"] = int(of_group["detections_in_zone"][index])
        entry["at_group"] = bool(of_group["at_group"][index])
        own = {
            name: float(value[index]) for name, value in reach.asset_inputs(facts, group).items()
        }
        added |= {name: round(value, risk.DIGITS) for name, value in own.items()}
        reason = None if group in saved["trees"] else FEW_ANSWERS
        reason = AT_GROUP if entry["at_group"] else reason
        entry["no_chance"], entry["chances"] = reason, None
        if reason is None:
            row = np.array([[(inputs | own)[name] for name in saved["names"][group]]])
            entry["chances"] = ranks(saved, group, reach.tree_values(saved["trees"][group], row))
        groups.append(entry)
    return {"groups": groups, "inputs": added, "models_made_at": saved["made_at"]}


def ranks(saved: dict, group: str, values: dict[int, np.ndarray]) -> list[dict]:
    """Return, for each number of hours, the rank of the value: the share of the alerts that
    gave the trees with a smaller value. No question has a percentage (section 11.37), and a
    question with hypothesis 1 false has no rank: its trees only give rule 9 to more hours."""
    found = []
    for hours, value in values.items():
        if (group, hours) in config.REACH_NO_CHANCE:
            found.append({"hours": hours, "kind": None, "chance": None, "rank": None})
            continue
        reference = saved["reference"][group][hours]
        # The reference has its values with the decimals of a saved file: so has the value here.
        smaller = float(np.searchsorted(reference, round(float(value[0]), risk.DIGITS)))
        rank = round(smaller / len(reference), 3)
        # The test of 2025 and 2026 had too few answers yes: no question is tested (11.37).
        found.append({"hours": hours, "kind": "rank", "chance": None, "rank": rank} | NOT_TESTED)
    return found
