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

from chispa import config, pool, weather_fetch
from chispa.inputs import alert_inputs, alert_layers, alert_moments
from chispa.parts import confidence, front_chance, reach, size
from chispa.parts import fit as models
from chispa.store import to_text

PARTS = (confidence, size, front_chance, reach)
# The form of the time of the first detection in the name of a file, in UTC.
FIRST = "%Y%m%dT%H%M%S"
# The name of each moment in the event record.
NAMES = {"0": "at_30_minutes", "24": "at_24_hours"}
OLD_PART = "the saved part is not that of the question of now: run `chispa fit`"


def read_span(store: sqlite3.Connection, raw_dir: Path, now: datetime) -> alert_moments.Span:
    """Return what the rows of the alerts of the last days read from the store.

    An alert of the days before those days can have its last moment in them: the span starts
    that much earlier. `config.py` has the days.
    """
    longest = max(alert_moments.moment_seconds().values())
    oldest = now - timedelta(days=config.RISK_LIVE_DAYS, seconds=longest)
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
    since = (now - timedelta(days=config.RISK_LIVE_DAYS)).timestamp()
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
        for part in PARTS
    }


def older_alerts(fitted: dict, now: datetime) -> dict:
    """Return the older alerts that the factor of the confidence reads: the rows of the pool of
    the year of now and of the year before it, with their outcomes, and the rows after the
    time of the test (`pool.read_after`)."""
    rows = []
    for year in (now.year - 1, now.year):
        if (config.POOL_DIR / f"{year}.csv").exists():
            rows += pool.read(config.POOL_DIR, year) + pool.read_after(config.POOL_DIR, year)
    if not rows:
        raise RuntimeError("The pool has no rows of the last two years. Run `chispa pool` first.")
    return confidence.past(fitted, rows)


def make(named: dict, row: dict | str, fitted: dict, older: dict | None) -> dict:
    """Return the content of the file of one alert at one moment: the facts of its row, the
    answer of each part and the inputs. In the place of a row, a moment with no row has the
    reason. A part with no saved file of now says so, and the other parts give their answers.
    """
    if isinstance(row, str):
        return named | {"no_answer": row}
    parts = {}
    for part in PARTS:
        saved = fitted[part.NAME]
        if saved is None:
            parts[part.NAME] = {"no_answer": OLD_PART}
            continue
        found = part.answer(saved, row, older) if part is confidence else part.answer(saved, row)
        parts[part.NAME] = None if found is None else found | {"model": saved["mark"]}
    facts = {"detections": row["detections"], "lat": round(row["lat"], 5)}
    facts |= {"lon": round(row["lon"], 5), "only_inpe_goes": row["only_inpe_goes"]}
    facts |= {"near_earlier": row["earlier_alert"]}
    facts |= {"weather_open_meteo_days": row["weather_open_meteo_days"]}
    inputs = {name: round(value, models.DIGITS) for name, value in row["inputs"].items()}
    return named | facts | {"parts": parts, "inputs": inputs}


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
        older = older_alerts(fitted[confidence.NAME], now) if fitted[confidence.NAME] else None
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
