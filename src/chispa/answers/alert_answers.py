"""The answer file of an alert at a moment: one file with the answer of each part.

A live pass makes the row of each alert with a new moment (`inputs/alert_inputs.py`), and each
part gives its answer for that row from its saved file (`parts/`). This module puts the answers
of one alert at one moment in one JSON file that does not change, and it gives the event record
the answers of one event from those files. Thus no part waits for the file of a different
part, and the record only reads a file. A later run can score the files against what came:
they are data that no model has read. `docs/method.md` section 11.43 gives the rules.
"""

import json
import os
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from chispa import config, parts
from chispa.fusion.store import to_text
from chispa.inputs import alert_inputs, alert_layers, alert_moments, pool
from chispa.parts import fit as models
from chispa.sources import weather_fetch

# The form of the time of the first detection in the name of a file, in UTC.
FIRST = "%Y%m%dT%H%M%S"
OLD_PART = "the saved part is not that of the question of now: run `chispa fit`"
# The start of the note of an event record with no answer. `why_no_file` adds the one cause.
NO_FILE = "The alert that started the event has no answer file at this time: no confidence, "
NO_FILE += "no size and no reach. "


def read_span(store: sqlite3.Connection, raw_dir: Path, now: datetime) -> alert_moments.Span:
    """Return what the rows of the alerts of the last days read from the store.

    An alert of the days before those days can have its last moment in them: the span starts
    that much earlier. `config.py` has the days.
    """
    longest = max(alert_moments.moment_seconds().values())
    oldest = now - timedelta(days=config.ANSWERS_LIVE_DAYS, seconds=longest)
    # The span ends before its last time: a detection of the time of now is in it.
    times = (oldest, now + timedelta(seconds=1))
    return alert_moments.read(store, alert_layers.region_rings(raw_dir), times)


def path_of(folder: Path, moment: str, first: alert_moments.First) -> Path:
    """Return the file of one alert at one moment, in the folder of the year of the alert.

    The name has the first detection of the alert, and not its id: an id can go to a
    different alert when the store gets older rows. Two alerts that came in one poll have the
    same time, thus the name also has the place. Two alerts of one poll can be at one place,
    on different days: thus it also has the observation time.
    """
    available, observed = (datetime.fromtimestamp(time, UTC).strftime(FIRST) for time in first[:2])
    name = f"{available}_{observed}_{first[2]:.5f}_{first[3]:.5f}_{moment}.json"
    return folder / available[:4] / name


def due(span: alert_moments.Span, now: datetime, folder: Path) -> list[tuple[int, str]]:
    """Return (alert, moment) for each moment of a unit of the span with no file in a folder.

    A moment counts if it is in the last days (`config.py`) and not after the time of now.
    """
    since = (now - timedelta(days=config.ANSWERS_LIVE_DAYS)).timestamp()
    found = []
    for alert, first in span.first.items():
        for moment, seconds in alert_moments.moment_seconds().items():
            in_time = since <= first[0] + seconds <= now.timestamp()
            if in_time and not path_of(folder, moment, first).exists():
                found.append((first[0], alert, moment))
    return [(alert, moment) for _, alert, moment in sorted(found)]


def head(alert: int, moment: str, first: alert_moments.First) -> dict:
    """Return the fields that name an alert at a moment: its id, its moment and its first
    detection. The file of an answer has its name from them (`path_of`)."""
    at = first[0] + alert_moments.moment_seconds()[moment]
    times = (datetime.fromtimestamp(time, UTC) for time in (at, *first[:2]))
    moment_at, available, observed = (to_text(time) for time in times)
    named = {"alert": alert, "moment_h": moment, "moment_at": moment_at}
    named |= {"first_available_at": available, "first_observed_at": observed}
    return named | {"first_lat": first[2], "first_lon": first[3]}


def load_parts() -> dict[str, dict | None]:
    """Return the saved file of each part. None: a part has no file of its question of now."""
    return {
        part.NAME: models.load(part.NAME, part.question(), getattr(part, "TREES", False))
        for part in parts.PARTS
    }


def older_alerts(fitted: dict[str, dict | None], now: datetime) -> dict[str, dict]:
    """Return what each part reads from the older alerts, by the name of the part. A part with
    the function `past` reads them: the rows of the pool of the year of now and of the year
    before it, with their outcomes, and the rows after the time of the test
    (`pool.read_after`). With no such part, this reads no file."""
    readers = [part for part in parts.PARTS if hasattr(part, "past") and fitted[part.NAME]]
    rows = []
    for year in (now.year - 1, now.year) if readers else ():
        if (config.POOL_DIR / f"{year}.csv").exists():
            rows += pool.read(config.POOL_DIR, year) + pool.read_after(config.POOL_DIR, year)
    if readers and not rows:
        raise RuntimeError("The pool has no rows of the last two years. Run `chispa pool` first.")
    return {part.NAME: part.past(fitted[part.NAME], rows) for part in readers}


def make(named: dict, row: dict | str, fitted: dict, older: dict[str, dict]) -> dict:
    """Return the content of the file of one alert at one moment: the facts of its row, the
    answer of each part and the inputs. In the place of a row, a moment with no row has the
    reason. A part with no saved file of now says so, and the other parts give their answers.
    """
    if isinstance(row, str):
        return named | {"no_answer": row}
    said = {}
    for part in parts.PARTS:
        saved = fitted[part.NAME]
        if saved is None:
            said[part.NAME] = {"no_answer": OLD_PART}
            continue
        found = part.answer(saved, row, older.get(part.NAME))
        said[part.NAME] = None if found is None else found | {"model": saved["mark"]}
    for rule in parts.RULES:  # A part with fixed rules has no saved file.
        said[rule.NAME] = rule.answer(row)
    facts = {"detections": row["detections"], "lat": round(row["lat"], 5)}
    facts |= {"lon": round(row["lon"], 5), "only_inpe_goes": row["only_inpe_goes"]}
    facts |= {"near_earlier": row["earlier_alert"]}
    facts |= {"weather_open_meteo_days": row["weather_open_meteo_days"]}
    inputs = {name: round(value, models.DIGITS) for name, value in row["inputs"].items()}
    return named | facts | {"parts": said, "inputs": inputs}


def save(answer: dict, folder: Path, made_at: datetime) -> Path:
    """Save the answer of one alert at one moment, and return its file.

    The file has `made_at`: the time when it was complete. A file never changes: the answer
    stays as we gave it. If the file exists, this stops with `FileExistsError`, also when a
    different pass made it at the same time.
    """
    times = (answer["first_available_at"], answer["first_observed_at"])
    seconds = [int(datetime.fromisoformat(time).timestamp()) for time in times]
    path = path_of(folder, answer["moment_h"], (*seconds, answer["first_lat"], answer["first_lon"]))
    # A reader must not get a part of a file: the name is final only when the file is complete.
    # Two passes can make one answer at one time: each has its own part, and a link does not
    # replace a file that exists. Thus the second pass changes nothing.
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    path.parent.mkdir(parents=True, exist_ok=True)
    part.write_text(json.dumps(answer | {"made_at": to_text(made_at)}, indent=1))
    try:
        os.link(part, path)
    except FileExistsError:
        raise FileExistsError(f"{path} exists: a file of an answer does not change.") from None
    finally:
        part.unlink()
    return path


def first_of(found: dict, alert: int) -> alert_moments.First | None:
    """Return the first detection of an alert, from the detections of its event. None: the
    event has no detection of that alert.

    Of the detections with the first time when CHISPA had them, it is the first in the sequence
    of the observation time, the latitude and the longitude: the rule of
    `alert_detections.first_of_each`. No id of the store is in this rule.
    """
    own = found["issued"] == alert
    if not own.any():
        return None
    names = ("available", "observed", "lat", "lon")
    first = min(zip(*(found[name][own].tolist() for name in names), strict=True))
    return int(first[0]), int(first[1]), float(first[2]), float(first[3])


def of_event(folder: Path, found: dict, event_id: int, as_of: datetime) -> dict[str, dict]:
    """Return the saved answers of one event at the as-of time, for each moment with a file.

    `found` has the detections of the event. The answers are those of the alert that started
    the event, from the files that were complete at the as-of time. A file has the first
    detection of its alert in its name (`path_of`). The inputs stay in the file.
    """
    first, saved = first_of(found, event_id), {}
    for moment in models.RECORD_MOMENTS if first else ():
        path = path_of(folder, moment, first)
        if not path.exists():
            continue
        answer = json.loads(path.read_text())
        if datetime.fromisoformat(answer["made_at"]) <= as_of:
            saved[moment] = {key: value for key, value in answer.items() if key != "inputs"}
    return saved


def why_no_file(found: dict, event_id: int, as_of: datetime, raw_dir: Path) -> str:
    """Return the note for an event with no answer of `of_event`, with its one cause.

    The causes, in this sequence: the alert did not start in the region, thus it is not a unit
    and gets no file; or its first moment did not come. Else the note says what was found: the
    folder has no file that was complete by the as-of time, and the cause is not known here.
    The note reads no answer file: a file that a later pass made is not a fact of the as-of
    time, and the same event at the same time must give the same note.
    """
    first = first_of(found, event_id)
    if first is None:
        return NO_FILE + "The event has no detection of that alert."
    try:
        rings = alert_layers.region_rings(raw_dir)
    except FileNotFoundError:
        cause = "The cause is not known: the file of the border of the biome is absent. "
        return NO_FILE + cause + "Run `chispa fetch border`."
    if not alert_layers.in_region(rings, np.array([first[2]]), np.array([first[3]]))[0]:
        cause = "Its first detection is not in the Pantanal biome of Brazil. "
        return NO_FILE + cause + "The parts answer only for an alert that started in the biome."
    wait = min(alert_moments.moment_seconds().values())
    due_at = datetime.fromtimestamp(first[0] + wait, UTC)
    if as_of < due_at:
        cause = f"Its first file is due from {to_text(due_at)}, {wait / 60:.0f} minutes after "
        return NO_FILE + cause + "CHISPA had its first detection."
    cause = "The alert started in the biome, and its first moment came. "
    return NO_FILE + cause + "The folder of the answers has no file that was complete by this time."


def record_fields(saved: dict[str, dict], has_front: bool, as_of: datetime) -> tuple[dict, list]:
    """Return the fields of the event record that come from the answer files, and the notes.

    `saved` has the answers of `of_event`. Each part gives the value of its own field
    (`record` of the part), from the files and from two facts of the event: if it has a front,
    and the as-of time. A part that is not in the gate of an alert (`config.py`) gives no
    value: its field is None. A moment with no answer gives a note with the reason.
    """
    notes = [
        f"No answer of the parts {models.RECORD_MOMENTS[moment].replace('_', ' ')}: "
        f"{one['no_answer']}."
        for moment, one in saved.items()
        if "no_answer" in one
    ]
    event = {"has_front": has_front, "as_of": as_of}
    fields = dict.fromkeys(part.FIELD for part in parts.PARTS)
    for part in parts.PARTS:
        if part.NAME in config.ALERT_PARTS and fields[part.FIELD] is None:
            fields[part.FIELD] = part.record(saved, event)
    return fields, notes


def update(store_path: Path, raw_dir: Path, now: datetime, project: str | None) -> str:
    """Make the file of each alert with a new moment, and return one line for `chispa update`.

    The steps: the moments with no file, the fetch of the weather that their rows read, the
    rows, and the answer of each part. A layer or the weather can be absent. Then the line says
    so: the pass is complete with no answer, and the next pass does this step again.
    """
    fitted, folder = load_parts(), config.ANSWERS_DIR
    try:
        span = read_span(sqlite3.connect(store_path), raw_dir, now)
        waiting = due(span, now, folder)
        needs = alert_inputs.weather_needs(span, waiting)
        if needs:  # The fetch step: the rows of the next step read files only.
            weather_fetch.for_rows(raw_dir, needs, project)
        weather = alert_layers.read_weather(raw_dir, needs) if needs else None
        record = alert_inputs.Record(span, weather, raw_dir, {})
        older = older_alerts(fitted, now)
        made = [
            make(head(alert, moment, span.first[alert]), row, fitted, older)
            for alert, moment, row in alert_inputs.rows(record, waiting)
        ]
    except (RuntimeError, OSError, ValueError) as error:
        return f"answers: no answer. {error}"
    new = 0
    for one in made:
        try:
            save(one, folder, datetime.now(UTC))
        except FileExistsError:  # A different pass made this answer first: it stays.
            continue
        new += 1
    old = sorted(name for name, saved in fitted.items() if saved is None)
    note = f" No saved part of now: {', '.join(old)}. Run `chispa fit`." if old else ""
    return f"answers: {new} new files.{note}"
