"""The rows of the pool: each alert of one year at each moment, with its inputs and its outcomes.

`inputs/pool.py` has the file of the pool, which each model reads. This module makes the rows of one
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
from chispa.evaluation.inputs import load_fires
from chispa.evaluation.match import Fields, Pairs, match
from chispa.evaluation.monitor_fires import known_until, monitor_fires, month_of_test
from chispa.grid import pantanal_grid
from chispa.inputs import alert_assets, alert_inputs, alert_layers, alert_moments
from chispa.inputs.pool import HEAD, MARKS, OUTCOMES


def input_rows(record: alert_inputs.Record, times: tuple[float, float]) -> list[dict]:
    """Return the row of each unit of the span of a record at each moment, with no outcome.

    `times` has two times in seconds: a moment is asked if it is after the first and not after
    the second. A moment with no row is not in the answer: the alert is a part of an older
    event then, or its place has no weather.
    """
    seconds = alert_moments.moment_seconds()
    asked = [
        (alert, moment)
        for alert, first in record.span.first.items()
        for moment in alert_moments.MOMENTS
        if times[0] < first[0] + seconds[moment] <= times[1]
    ]
    return [made for _, _, made in alert_inputs.rows(record, asked) if isinstance(made, dict)]


def event_fires(detections: Fields, pairs: Pairs, fires: Fields) -> dict[int, frozenset]:
    """Return the counted fires that each event matches."""
    counted = fires["counted"][pairs[1]]
    links = np.unique(np.stack([detections["event"][pairs[0][counted]], pairs[1][counted]]), axis=1)
    found: dict[int, set] = {}
    for event, fire in zip(*links.tolist(), strict=True):
        found.setdefault(event, set()).add(fire)
    return {event: frozenset(numbers) for event, numbers in found.items()}


def detection_fires(
    detections: Fields, pairs: Pairs, fires: Fields
) -> tuple[np.ndarray, np.ndarray]:
    """Return the counted fires of each detection, as two arrays.

    The fires of the detection at position d are `fire[first[d] : first[d + 1]]`.
    """
    counted = fires["counted"][pairs[1]]
    order = np.argsort(pairs[0][counted], kind="stable")
    positions, fire = pairs[0][counted][order], pairs[1][counted][order]
    first = np.searchsorted(positions, np.arange(len(detections["event"]) + 1))
    return first, fire


def seen_first(detections: Fields, pairs: Pairs, fires: Fields) -> dict[int, int]:
    """Return, for each counted fire, the alert that saw it first.

    That alert had the match with the earliest `available` time. If two alerts have a match
    at that time, it is the alert with the smaller id.
    """
    counted = fires["counted"][pairs[1]]
    position, fire = pairs[0][counted], pairs[1][counted]
    order = np.lexsort((detections["issued"][position], detections["available"][position], fire))
    numbers, starts = np.unique(fire[order], return_index=True)
    alerts = detections["issued"][position[order][starts]]
    return dict(zip(numbers.tolist(), alerts.astype(int).tolist(), strict=True))


def sized(rows: list[dict], first: dict[int, int], area_ha: np.ndarray) -> list[dict]:
    """Return each row with the size of its alert, and a mark for an alert on a known fire.

    `size_ha` is the area of the largest fire that the alert saw first: a new fire. With no
    such fire it is 0: no mapped fire. `known` says that the detections of the alert at the
    moment match a fire that a different alert saw first: the models of a new fire do not
    learn from that alert.
    """
    largest: dict[int, float] = {}
    for fire, alert in first.items():
        largest[alert] = max(largest.get(alert, 0.0), float(area_ha[fire]))
    found = []
    for row in rows:
        own = [fire for fire in row["own_fires"] if first[fire] == row["alert"]]
        size = {"size_ha": largest.get(row["alert"], 0.0)}
        found.append(row | size | {"known": len(own) < len(row["own_fires"])})
    return found


def with_outcomes(rows: list[dict], detections: Fields, matched: tuple) -> list[dict]:
    """Return the rows with the outcomes of the map.

    `detections` has the arrays of the span of the rows, and `matched` the matches and the
    fires of the year. `matched` in a row: the event of the alert at the end of the year
    matches a counted fire. `size_ha` is the area of the largest fire that the alert saw first,
    or 0, and `known` says that the alert is on a fire that a different alert saw first
    (`sized`).
    """
    pairs, fires = matched
    fires_of = event_fires(detections, pairs, fires)
    first_link, link_fire = detection_fires(detections, pairs, fires)
    for row in rows:
        spans = [link_fire[first_link[d] : first_link[d + 1]] for d in row["positions"].tolist()]
        row["own_fires"] = frozenset(np.concatenate(spans).tolist())
        # The event of the alert at the end of the year: each of its detections is in it.
        row["matched"] = bool(fires_of.get(int(detections["event"][row["positions"][0]])))
    return sized(rows, seen_first(detections, pairs, fires), fires["area_ha"])


def with_fronts(rows: list[dict], store: sqlite3.Connection, year: int) -> list[dict]:
    """Return the rows with `front_24h`: the event of the alert had a VIIRS pixel of FIRMS that
    CHISPA had 24 hours after the first detection of the alert. None: those hours end after
    the year, and the pixels of the next year are not read.
    """
    pixels, merges = front_alerts.load(store, year)
    alerts = sorted({(row["alert"], row["first_available"]) for row in rows})
    column = config.FRONT_ALERT_DELAYS_H.index(config.ALERT_SECOND_MOMENT_H)
    sizes = front_alerts.front_sizes(alerts, pixels, merges)[:, column]
    front = {alert: bool(size > 0) for (alert, _), size in zip(alerts, sizes, strict=True)}
    end = datetime(year + 1, 1, 1, tzinfo=UTC).timestamp() - config.ALERT_SECOND_MOMENT_H * 3600
    return [
        row | {"front_24h": front[row["alert"]] if row["first_available"] <= end else None}
        for row in rows
    ]


def with_arrivals(rows: list[dict], detections: Fields, matched: tuple, reads: tuple) -> list:
    """Return the rows with `hours_<group>` for each group of assets: the hours from the moment
    of a row to the first VIIRS pixel of its fire in the zone of the group.

    The fire of a row is each counted fire that its alert saw first. With no such pixel the
    hours are infinity, and a pixel before the moment gives a number below zero. None: the
    longest hours of a question end after the year, and the pixels of the next year are not
    read. `reads` has the layers of the assets and the year.
    """
    (pairs, fires), (assets, year) = matched, reads
    first = seen_first(detections, pairs, fires)
    counted = fires["counted"][pairs[1]] & (detections["family"][pairs[0]] == "viirs")
    position, fire = pairs[0][counted], pairs[1][counted]
    owner = np.array([first[number] for number in fire.tolist()], dtype=np.int64)
    observed = detections["observed"][position].astype(float)
    places = (detections["lat"][position], detections["lon"][position])
    spot = alert_assets.on_grid(assets.grid, *places)
    last = datetime(year + 1, 1, 1, tzinfo=UTC).timestamp() - max(config.REACH_HOURS) * 3600
    for group, one in assets.groups.items():
        inside, seen = one.zone[spot], {}
        for alert, time in zip(owner[inside].tolist(), observed[inside].tolist(), strict=True):
            seen[alert] = min(seen.get(alert, np.inf), time)
        for row in rows:
            hours = (seen.get(row["alert"], np.inf) - row["at"]) / 3600
            row[f"hours_{group}"] = hours if row["at"] <= last else None
    return rows


def year_rows(
    year: int, store_path: Path, raw_dir: Path, after: bool = False
) -> tuple[list[dict], int]:
    """Return the rows of one year, and the number of alerts that are not units.

    A year with an annual map has its fires from the store. A year with no annual map has the
    fires of the Monitor map, and its rows stop at the last moment with a known outcome, not
    later than the time of `config.POOL_SEEN_UNTIL`: the later alerts are the test.
    `after`: the rows of that year after that time, with the outcomes of the Monitor map as it
    is now. No model learns from them. The factor of a live alert reads their outcomes.
    """
    store = sqlite3.connect(store_path)
    times, last = (-np.inf, np.inf), date(year, 12, 31)
    if year in config.YEAR_ROLES:
        numbers = np.load(store_path.parent / "fires" / f"{year}.npz")["numbers"]
        fires = load_fires(store, year)
    else:
        month = None if after else month_of_test()
        numbers, fires, month = monitor_fires(year, raw_dir, store_path.parent, month)
        cut, known = config.POOL_SEEN_UNTIL.timestamp(), known_until(year, month)
        times = (cut, known.timestamp()) if after else (-np.inf, min(known.timestamp(), cut))
        last = datetime.fromtimestamp(times[1], UTC).date()
    if times[0] >= times[1]:  # The map has no outcome after the time of the test yet.
        return [], 0
    rings = alert_layers.region_rings(raw_dir)
    span = alert_moments.read(store, rings, alert_moments.year_times(year))
    # The weather of ERA5-Land only: a row of the pool reads no answer of Open-Meteo.
    days = config.ALERT_WEATHER_LATE_DAYS + max(config.ALERT_RAIN_DAYS)
    first = date(year, 1, 1) - timedelta(days=days)
    weather = alert_layers.read_weather(raw_dir, (first, last, set()))
    record = alert_inputs.Record(span, weather, raw_dir, {})
    rows = input_rows(record, times)
    matched = (match(span.detections, numbers, pantanal_grid(), fires), fires)
    rows = with_fronts(with_outcomes(rows, span.detections, matched), store, year)
    # The zones of the groups of assets do not change with the day: the layers of one day have them.
    assets = alert_inputs.layers_on(record, last).assets
    rows = with_arrivals(rows, span.detections, matched, (assets, year))
    return [flat(row, year) for row in rows], span.out


def flat(row: dict, year: int) -> dict:
    """Return a row as one level of names: the head, the marks, the outcomes, then each input."""
    known = row | {"year": year}
    known |= {f"at_{group}": facts["at_group"] for group, facts in row["assets"].items()}
    head = {name: known[name] for name in (*HEAD, *MARKS, *OUTCOMES)}
    return head | dict(sorted(row["inputs"].items()))
