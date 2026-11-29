"""The growth risk of the alerts of now, from the saved models.

The evaluation scores the growth risk on recorded years. This module makes the growth risk of
each new alert at its two moments. The row of an alert comes from `inputs/alert_inputs.py`:
the function that makes the rows of the pool. An alert that does not start in the region is
not a unit, and it gets no file.
This module loads the saved models and the known outcomes (`risk_files.py`), and it imports no
module of the evaluation. It gets the weather that is absent (`risk_weather.py`). The answer
of an alert at a moment is one JSON object in a file that does not change, and the event
record reads it. `docs/method.md` section 11.35 gives the rules.
"""

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from chispa import config, risk, risk_files, risk_weather
from chispa.inputs import alert_inputs, alert_layers, alert_moments
from chispa.store import to_text

ONLY_GOES = "only GOES rows of INPE"
NEAR_EARLIER = "near an earlier alert"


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


def due(span: alert_moments.Span, now: datetime, folder: Path) -> list[tuple[int, str]]:
    """Return (alert, moment) for each moment of a unit of the span with no file in a folder.

    A moment counts if it is in the last days (`config.py`) and not after the time of now.
    """
    since = (now - timedelta(days=config.RISK_LIVE_DAYS)).timestamp()
    found = []
    for alert, first in span.first.items():
        for moment, seconds in alert_moments.moment_seconds().items():
            in_time = since <= first[0] + seconds <= now.timestamp()
            if in_time and not risk_files.path_of(folder, moment, first).exists():
                found.append((first[0], alert, moment))
    return [(alert, moment) for _, alert, moment in sorted(found)]


def head(alert: int, moment: str, first: alert_moments.First) -> dict:
    """Return the fields that name an alert at a moment: its id, its moment and its first
    detection. The file of an answer has its name from them (`risk_files.path_of`)."""
    at = first[0] + alert_moments.moment_seconds()[moment]
    times = (datetime.fromtimestamp(time, UTC) for time in (at, *first[:2]))
    moment_at, available, observed = (to_text(time) for time in times)
    named = {"alert": alert, "moment_h": moment, "moment_at": moment_at}
    named |= {"first_available_at": available, "first_observed_at": observed}
    return named | {"first_lat": first[2], "first_lon": first[3]}


def of_row(named: dict, row: dict | str) -> dict:
    """Return what the answer of an alert at a moment has from its row: its place, its marks
    and its inputs. In the place of a row, a moment with no row has the reason."""
    if isinstance(row, str):
        return named | {"no_answer": row}
    no_percentage = ONLY_GOES if row["only_inpe_goes"] else None
    return named | {
        "detections": row["detections"],
        "lat": round(row["lat"], 5),
        "lon": round(row["lon"], 5),
        "near_earlier": row["earlier_alert"],
        "no_percentage": no_percentage or (NEAR_EARLIER if row["near_earlier"] else None),
        "weather_open_meteo_days": row["weather_open_meteo_days"],
        "values": row["inputs"],
        "at_s": row["at"],
    }


def answer(one: dict, saved: dict) -> dict:
    """Return the answer of one alert at one moment from its inputs and the saved models.

    `one` has the alert, its inputs and its marks. An alert with only GOES rows of INPE, and an
    alert near an earlier alert, get the rank of each limit and no chance.
    """
    values = one.pop("values")
    found = risk.limits(saved, values, one["moment_h"], one.pop("at_s"))
    if one["no_percentage"]:
        found = [limit | {"chance": None} for limit in found]
    made = {"models_made_at": saved["made_at"], "map_months": saved["map"]}
    inputs = {name: round(value, risk.DIGITS) for name, value in values.items()}
    return one | {"limits": found, "inputs": inputs} | made


def read_all(
    span: alert_moments.Span, raw_dir: Path, waiting: list[tuple], project: str | None
) -> list[dict]:
    """Return each waiting moment of an alert with its row, or with the reason for no answer.

    `waiting` has (alert, moment). This first gets the weather that the rows read and that is
    not on disk: the files of ERA5-Land, then Open-Meteo for the later days.
    """
    needs = alert_inputs.weather_needs(span, waiting)
    # With no row to make, no weather is read.
    weather = risk_weather.load(raw_dir, needs, project) if needs else None
    record = alert_inputs.Record(span, weather, raw_dir, {})
    return [
        of_row(head(alert, moment, span.first[alert]), row)
        for alert, moment, row in alert_inputs.rows(record, waiting)
    ]


def answers(
    span: alert_moments.Span, raw_dir: Path, waiting: list[tuple], project: str | None
) -> list[dict] | None:
    """Return the answer of each waiting moment. None: no saved models are those of now."""
    saved = risk_files.load_models(config.RISK_MODELS_PATH)
    if saved is None:
        return None
    saved["past"] = risk_files.as_arrays(saved["past"])
    read = read_all(span, raw_dir, waiting, project)
    return [one if "no_answer" in one else answer(one, saved) for one in read]


def update(store_path: Path, raw_dir: Path, now: datetime, pull: tuple) -> str:
    """Make the file of each alert with a new moment, and return one line for `chispa update`.

    A layer or the weather can be absent. Then the line says so: the update is complete with
    no answer, and the next update does this step again.
    """
    note = risk_files.keep_current(store_path, raw_dir, now, pull)
    folder = config.RISK_LIVE_DIR
    try:
        span = read_span(sqlite3.connect(store_path), raw_dir, now)
        waiting = due(span, now, folder)
        made = answers(span, raw_dir, waiting, pull[0]) if waiting else []
    except (RuntimeError, OSError, ValueError) as error:
        return f"growth risk: no answer. {error}"
    if made is None:
        return f"growth risk: no saved models. {note or 'The next update makes them.'}"
    new = []
    for one in made:
        try:
            risk_files.save(one, folder, datetime.now(UTC))
        except FileExistsError:  # A different update made this answer first: it stays.
            continue
        new.append(one)
    chances = [[limit["chance"] for limit in one.get("limits", [])] for one in new]
    count = sum(any(chance is not None for chance in of_one) for of_one in chances)
    line = f"growth risk: {len(new)} new files, {count} with a percentage."
    return f"{line} {note}" if note else line
