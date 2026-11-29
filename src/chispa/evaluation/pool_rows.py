"""The rows of the pool: each alert of one year at each moment, with its inputs and its outcomes.

`pool.py` has the file of the pool, which each model reads. This module makes the rows of one
year. `inputs/alert_inputs.py` makes each row with its inputs, by the rules of
`docs/method.md` section 7.4: the live step calls the same function for an alert of now.
This module adds what only a past alert has: its outcomes, from the map of the year and from
the later detections.
"""

import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np

from chispa import config
from chispa.evaluation import front_alerts
from chispa.evaluation.confidence import detection_fires, event_fires
from chispa.evaluation.inputs import load_fires
from chispa.evaluation.match import Fields, match
from chispa.evaluation.pool import HEAD, MARKS, OUTCOMES
from chispa.evaluation.risk import seen_first, sized_rows
from chispa.evaluation.risk_test import known_until, monitor_fires, month_of_test
from chispa.grid import pantanal_grid
from chispa.inputs import alert_inputs, alert_layers, alert_moments


def input_rows(record: alert_inputs.Record, until: float | None) -> list[dict]:
    """Return the row of each unit of the span of a record at each moment, with no outcome.

    `until` is the last time of a moment, or None for no limit. A moment with no row is not in
    the answer: the alert is a part of an older event then, or its place has no weather.
    """
    seconds = alert_moments.moment_seconds()
    asked = [
        (alert, moment)
        for alert, first in record.span.first.items()
        for moment in alert_moments.MOMENTS
        if until is None or first[0] + seconds[moment] <= until
    ]
    return [made for _, _, made in alert_inputs.rows(record, asked) if isinstance(made, dict)]


def with_outcomes(rows: list[dict], detections: Fields, matched: tuple) -> list[dict]:
    """Return the rows with the outcomes of the map.

    `detections` has the arrays of the span of the rows, and `matched` the matches and the
    fires of the year. `matched` in a row: the event of the alert at the end of the year
    matches a counted fire. `size_ha` is the area of the largest fire that the alert saw first,
    or 0, and `known` says that the alert is on a fire that a different alert saw first
    (`evaluation/risk.py`).
    """
    pairs, fires = matched
    fires_of = event_fires(detections, pairs, fires)
    first_link, link_fire = detection_fires(detections, pairs, fires)
    for row in rows:
        spans = [link_fire[first_link[d] : first_link[d + 1]] for d in row["positions"].tolist()]
        row["own_fires"] = frozenset(np.concatenate(spans).tolist())
        # The event of the alert at the end of the year: each of its detections is in it.
        row["matched"] = bool(fires_of.get(int(detections["event"][row["positions"][0]])))
    return sized_rows(rows, seen_first(detections, pairs, fires), fires["area_ha"])


def with_fronts(rows: list[dict], store: sqlite3.Connection, year: int) -> list[dict]:
    """Return the rows with `front_24h`: the event of the alert had a VIIRS pixel of FIRMS that
    CHISPA had 24 hours after the first detection of the alert. None: those hours end after
    the year, and the pixels of the next year are not read.
    """
    pixels, merges = front_alerts.load(store, year)
    alerts = sorted({(row["alert"], row["first_available"]) for row in rows})
    column = config.FRONT_ALERT_DELAYS_H.index(config.SEVERITY_EVAL_HOURS)
    sizes = front_alerts.front_sizes(alerts, pixels, merges)[:, column]
    front = {alert: bool(size > 0) for (alert, _), size in zip(alerts, sizes, strict=True)}
    end = datetime(year + 1, 1, 1, tzinfo=UTC).timestamp() - config.SEVERITY_EVAL_HOURS * 3600
    return [
        row | {"front_24h": front[row["alert"]] if row["first_available"] <= end else None}
        for row in rows
    ]


def year_rows(year: int, store_path: Path, raw_dir: Path) -> tuple[list[dict], int]:
    """Return the rows of one year, and the number of alerts that are not units.

    A year with an annual map has its fires from the store. A year with no annual map has the
    fires of the Monitor map, and its rows stop at the last moment with a known outcome, not
    later than the time of `config.RISK_TEST_UNTIL`: the later alerts are the test.
    """
    store = sqlite3.connect(store_path)
    until, last = None, date(year, 12, 31)
    if year in config.YEAR_ROLES:
        numbers = np.load(store_path.parent / "fires" / f"{year}.npz")["numbers"]
        fires = load_fires(store, year)
    else:
        numbers, fires, month = monitor_fires(year, raw_dir, store_path.parent, month_of_test())
        limit = min(known_until(year, month), config.RISK_TEST_UNTIL)
        until, last = limit.timestamp(), limit.date()
    rings = alert_layers.region_rings(raw_dir)
    span = alert_moments.read(store, rings, alert_moments.year_times(year))
    # The weather of ERA5-Land only: a row of the pool reads no answer of Open-Meteo.
    days = config.RISK_WEATHER_LATE_DAYS + max(config.RISK_RAIN_DAYS)
    weather = alert_layers.read_weather(
        raw_dir, (date(year, 1, 1) - timedelta(days=days), last, set())
    )
    rows = input_rows(alert_inputs.Record(span, weather, raw_dir, {}), until)
    matched = (match(span.detections, numbers, pantanal_grid(), fires), fires)
    rows = with_fronts(with_outcomes(rows, span.detections, matched), store, year)
    return [flat(row, year) for row in rows], span.out


def flat(row: dict, year: int) -> dict:
    """Return a row as one level of names: the head, the marks, the outcomes, then each input."""
    known = row | {"year": year}
    known |= {f"at_{group}": facts["at_group"] for group, facts in row["assets"].items()}
    head = {name: known[name] for name in (*HEAD, *MARKS, *OUTCOMES)}
    return head | dict(sorted(row["inputs"].items()))
