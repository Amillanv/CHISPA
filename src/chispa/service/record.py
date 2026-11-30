"""The event record: all that CHISPA can say about one event at one time.

An alert, a tool and the dashboard read this one record. It has the state of the event, its
severity, its growth steps, what GOES examined, the growth forecast of its fronts, and the
answers of the parts for its first alert: the confidence, the size and the reach if it is a
fire, and the chance of a front.
Each part uses only data that was available at the as-of time, and the event is the event
as it was at that time (`fusion/issued.py`). A part that we cannot give is None, with a note.
"""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from chispa import config, parts
from chispa.answers import alert_answers, forecast_files
from chispa.fusion import fronts, growth, view
from chispa.fusion.fusion import LEVELS
from chispa.fusion.issued import Replay
from chispa.fusion.store import to_text
from chispa.inputs import alert_inputs, alert_layers
from chispa.parts import forecast as forecast_part
from chispa.parts import severity
from chispa.service import history

MERGES = (
    "SELECT CAST(strftime('%s', at) AS INTEGER), absorbed_id, into_id FROM merges WHERE at <= ?"
)
FIELDS = ("lat", "lon", "frp_mw", "family", "platform", "source", "high", "observed", "available")
FIELDS += ("estimated",)
DETECTIONS = """
SELECT d.lat, d.lon, d.frp_mw, d.sensor_family, d.platform, d.source, d.source_confidence = 'high',
       CAST(strftime('%s', d.observed_at) AS INTEGER),
       CAST(strftime('%s', d.available_at) AS INTEGER), d.available_estimated,
       m.level, m.issued_id
FROM detections d JOIN memberships m ON m.detection_id = d.id
WHERE m.issued_id IN ({marks}) AND d.available_at <= ? ORDER BY d.available_at, d.id
"""


def replay_at(store: sqlite3.Connection, as_of: datetime) -> Replay:
    """Return the groups of issued ids as they were at the as-of time."""
    replay = Replay([tuple(row) for row in store.execute(MERGES, (to_text(as_of),))])
    replay.advance(as_of.timestamp())
    return replay


def read(store: sqlite3.Connection, ids: list[int], as_of: datetime) -> dict:
    """Return the detections of an event at the as-of time, as one array for each field.

    The detections are in the sequence in which they became available.
    """
    query = DETECTIONS.format(marks=", ".join("?" * len(ids)))
    rows = store.execute(query, (*ids, to_text(as_of))).fetchall()
    if not rows:
        raise ValueError(f"The event {ids[0]} has no detection at {to_text(as_of)}.")
    columns = list(zip(*rows, strict=True))
    found = {name: np.array(column) for name, column in zip(FIELDS, columns, strict=False)}
    found["frp_mw"] = np.array(columns[2], dtype=float)
    found["level"] = np.array([LEVELS.index(level) for level in columns[10]])
    found["issued"] = np.array(columns[11])
    return found


def state(found: dict, event_id: int, as_of: datetime) -> dict:
    """Return the state of an event from its detections: the level, the times and the place."""
    rises = history.rises(found, event_id)
    last = datetime.fromtimestamp(int(found["observed"].max()), UTC)
    return {
        "event_id": event_id,
        "as_of": to_text(as_of),
        "level": LEVELS[int(found["level"][-1])],
        "level_changes": [
            {"at": _text(found["available"][i]), "level": LEVELS[int(found["level"][i])]}
            for i in rises
        ],
        "detections": len(found["lat"]),
        "sensor_families": sorted(set(found["family"].tolist())),
        "first_observed_at": _text(found["observed"].min()),
        # The fire is this old or older: no source says when it started.
        "hours_from_first_detection": round(
            (as_of.timestamp() - float(found["observed"].min())) / 3600, 2
        ),
        "last_observed_at": to_text(last),
        "newest_available_at": _text(found["available"].max()),
        "newest_observation_age_h": round((as_of - last).total_seconds() / 3600, 2),
        "max_frp_mw": None
        if np.isnan(found["frp_mw"]).all()
        else float(np.nanmax(found["frp_mw"])),
        "lat": round(float(found["lat"].mean()), 5),
        "lon": round(float(found["lon"].mean()), 5),
        "timeline": timeline(found),
    }


def timeline(found: dict) -> list[dict]:
    """Return the detections of an event for each day (UTC), with the sensor families of the day."""
    days = (found["observed"] // 86_400).astype(int)
    return [
        {
            "day": _text(day * 86_400)[:10],
            "detections": int((days == day).sum()),
            "sensor_families": sorted(set(found["family"][days == day].tolist())),
        }
        for day in np.unique(days).tolist()
    ]


def newest_detections(found: dict) -> list[dict]:
    """Return the newest detections of an event, the newest first. `config.py` gives how many."""
    order = np.argsort(-found["observed"], kind="stable")[: config.TOOL_MAX_DETECTIONS]
    return [
        {
            "lat": float(found["lat"][i]),
            "lon": float(found["lon"][i]),
            "observed_at": _text(found["observed"][i]),
            "sensor_family": str(found["family"][i]),
            "platform": str(found["platform"][i]),
            "source": str(found["source"][i]),
            "frp_mw": None if np.isnan(found["frp_mw"][i]) else float(found["frp_mw"][i]),
        }
        for i in order
    ]


def _text(seconds: float) -> str:
    return to_text(datetime.fromtimestamp(int(seconds), UTC))


def growth_steps(found: dict) -> list[dict]:
    """Return each growth step of an event, the oldest first. Less than two VIIRS passes: none.

    A step with no new pixel has no advance: "no measured advance" is not an advance of zero.
    """
    viirs = found["family"] == growth.SENSOR_FAMILY
    if viirs.sum() < 2:
        return []
    observed = found["observed"][viirs].astype(float)
    numbers = growth.passes(found["platform"][viirs], observed)
    return [
        {
            "at": _text(step["at"]),
            "hours_from_the_pass_before": round(step["hours"], 2),
            "new_pixels": step["new_pixels"],
            "advance_m": round(step["advance_m"]) if step["new_pixels"] else None,
            "direction_deg": None
            if step["direction_deg"] is None
            else round(step["direction_deg"]),
            "speed_m_h": None if step["speed_m_h"] is None else round(step["speed_m_h"]),
        }
        for step in growth.steps(found["lat"][viirs], found["lon"][viirs], numbers, observed)
    ]


def event_record(store: sqlite3.Connection, event_id: int, as_of: datetime, raw_dir: Path) -> dict:
    """Return the record of one event at the as-of time.

    `event_id` can be the id of an alert that merged into an older event before that time.
    Then the record is the record of the older event, and `event_id` in the answer is its id.
    """
    replay = replay_at(store, as_of)
    root = replay.root(event_id)
    found = read(store, replay.ids(event_id), as_of)
    record = state(found, root, as_of)
    steps = growth_steps(found)
    record |= {"growth": steps[-1] if steps else None, "growth_steps": steps, "notes": []}
    shown, count = history.passes(found, root)
    record |= {"passes": history.with_stops(shown, raw_dir), "pass_count": count}
    record["absorbed"] = history.absorbed(replay, root)
    record["newest_detections"] = newest_detections(found)
    last_seen = datetime.fromtimestamp(int(found["observed"].max()), UTC)
    newest = history.newest(found)
    place = (found["lat"][newest], found["lon"][newest])
    record["goes_view"] = view.goes_view(*place, last_seen, as_of, raw_dir)
    record["viirs_passes_after_last_detection"] = view.passes_after(found, as_of, raw_dir)
    record["severity"] = None
    if severity.NAME in config.ALERT_PARTS:
        _add_severity(record, found, raw_dir)
    return _add_answers(record, found, replay.ids(event_id), as_of)


def _add_answers(record: dict, found: dict, ids: list[int], as_of: datetime) -> dict:
    """Add what the parts of an alert said: the confidence, the size and the reach if it is a
    fire, and the forecast of the fronts or the chance of a front (`answers/alert_answers.py`).
    The answers
    are those of the alert that started the event, from its saved files."""
    saved = alert_answers.of_event(config.ANSWERS_DIR, found, record["event_id"], as_of)
    front = (found["family"] == fronts.SENSOR_FAMILY) & (found["source"] == fronts.SOURCE)
    fields, notes = alert_answers.record_fields(saved, bool(front.any()), as_of)
    forecast = None
    if forecast_part.NAME in config.ALERT_PARTS:
        forecast = forecast_files.of_event(config.FORECAST_LIVE_DIR, ids, as_of)
    # The forecast of the fronts has its field first: the answer of a part does not replace it.
    record |= {"forecast": None} | fields | ({} if forecast is None else {"forecast": forecast})
    record["notes"] += notes
    closed = [name for name in parts.names() if name not in config.ALERT_PARTS]
    if closed:
        record["notes"].append(
            f"Not in an alert: {', '.join(closed)}. The answers of a part are saved and scored "
            "before the record gives them."
        )
    if not saved:
        record["notes"].append(
            "The alert that started the event has no answer file at this time: no confidence, "
            "no size and no reach. A file is for an alert that started in the Pantanal biome of "
            "Brazil, from 30 minutes after its first detection."
        )
    return record


def _add_severity(record: dict, found: dict, raw_dir: Path) -> None:
    """Add the severity, which needs the layers of the place, and a note for an event that is
    not in the biome."""
    first_year = datetime.fromtimestamp(int(found["observed"].min()), UTC).year
    try:
        layers = alert_layers.load_places(raw_dir, alert_layers.cover_year(first_year))
    except RuntimeError as error:
        record["notes"].append(f"No severity: {error}")
        return
    advance_m = record["growth"]["advance_m"] if record["growth"] else None
    facts = alert_inputs.facts(found["lat"], found["lon"], found["frp_mw"], advance_m, layers)
    value, of_part = severity.score(facts)
    record["severity"] = {
        "value": round(value, 1),
        "points": {name: round(points, 1) for name, points in of_part.items()},
        "facts": {k: round(v, 2) if isinstance(v, float) else v for k, v in facts.items()},
    }
    rings = alert_layers.region_rings(raw_dir)
    if not alert_layers.in_region(rings, np.array([record["lat"]]), np.array([record["lon"]]))[0]:
        record["notes"].append(
            "The event is not in the Pantanal biome of Brazil. The land cover and the track "
            "record of the level have no check for this place."
        )
