"""The rows of the pool: each alert of one year at each moment, with its inputs and its outcomes.

`pool.py` has the file of the pool, which each model reads. This module makes the rows of one
year. The rules of a row (`docs/method.md` section 7.4): an alert is a unit if its first
detection is in the region. Its inputs read the detections in the region that CHISPA had at the
moment, the maps that existed on that day, and the fire activity near it from the store.
Its outcomes come from the map of the year and from the later detections.
"""

import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import partial
from pathlib import Path

import numpy as np

from chispa import confidence, config
from chispa.evaluation import front_alerts
from chispa.evaluation.confidence import detection_fires, event_fires
from chispa.evaluation.inputs import load_detections, load_fires
from chispa.evaluation.match import Fields, match
from chispa.evaluation.moments import at_moments, load_merges
from chispa.evaluation.pool import HEAD, MARKS, OUTCOMES
from chispa.evaluation.risk import seen_first, sized_rows
from chispa.evaluation.risk_mark import near_earlier
from chispa.evaluation.risk_test import known_until, monitor_fires, month_of_test
from chispa.fusion import LEVELS
from chispa.grid import pantanal_grid
from chispa.inputs import alert_detections, alert_inputs, alert_layers
from chispa.sources import weather

DAY_S = 86_400


def units(everything: Fields, raw_dir: Path) -> tuple[Fields, dict[int, tuple], int]:
    """Return the detections in the region, the first detection of each alert that is a unit,
    and the number of alerts that are not: they have a detection in the region, and their first
    detection is not in it. A first detection is (available, latitude, longitude).
    """
    rings = alert_layers.region_rings(raw_dir)
    inside = alert_layers.in_region(rings, everything["lat"], everything["lon"])
    first = {
        alert: tuple(float(everything[name][position]) for name in ("available", "lat", "lon"))
        for alert, position in alert_detections.first_of_each(everything).items()
        if inside[position]
    }
    with_some = set(np.unique(everything["issued"][inside]).astype(int).tolist())
    in_region = {name: values[inside] for name, values in everything.items()}
    return in_region, first, len(with_some - set(first))


@dataclass(frozen=True)
class Sources:
    """What the inputs of the rows of one year read: the fire activity of the store, the weather
    of each day from a first day, and the layers as they existed on the day of a moment."""

    raw_dir: Path
    start: date
    days: dict[str, np.ndarray]
    counts: np.ndarray
    place: tuple
    layers: dict  # The layers that a row asked for: a year has one set or two (`maps_on`).


def sources_of(store: sqlite3.Connection, raw_dir: Path, year: int, last: date) -> Sources:
    """Return the sources for the rows of one year with moments to the day `last`.

    The fire activity has the detections of the region from some days before the year: an
    alert of January reads the detections of December. The weather starts before the longest
    sum of rain of an alert of 1 January.
    """
    longest = max(config.RISK_RAIN_DAYS) + config.RISK_WEATHER_LATE_DAYS + 31
    start = (date(year, 1, 1) - timedelta(days=longest)).replace(day=1)
    first = datetime(year, 1, 1, tzinfo=UTC).timestamp() - config.CONFIDENCE_NEAR_DAYS * DAY_S
    times = (first, datetime(year + 1, 1, 2, tzinfo=UTC).timestamp())
    inside = partial(alert_layers.in_region, alert_layers.region_rings(raw_dir))
    counts, place = alert_detections.activity_of(store, times, inside)
    return Sources(raw_dir, start, weather.read_days(raw_dir, start, last), counts, place, {})


def layers_on(sources: Sources, day: date) -> alert_inputs.Layers:
    """Return the layers of a day, and keep them for the next row with the same maps."""
    maps = alert_layers.maps_on(day)
    if maps not in sources.layers:
        sources.layers[maps] = alert_inputs.layers_on(sources.raw_dir, day)
    return sources.layers[maps]


def weather_values(sources: Sources, found: dict, day: date) -> dict[str, float] | None:
    """Return the weather inputs of an alert on a day, or None: no weather at its place."""
    cell = weather.weather_grid().rows_cols(found["lat"].mean(), found["lon"].mean())
    series = {name: layer[:, cell[0], cell[1]] for name, layer in sources.days.items()}
    late = alert_layers.late_weather_inputs(series, (day - sources.start).days)
    return None if np.isnan(list(late.values())).any() else late


def input_row(found: dict, first: tuple, at: float, sources: Sources) -> dict | None:
    """Return the inputs and the facts of one alert at one moment. None: no weather at its place.

    `found` has the detections of its event in the region at the moment, `first` its first
    detection, and `at` the time of the moment in seconds.
    """
    day = datetime.fromtimestamp(at, UTC).date()
    late = weather_values(sources, found, day)
    if late is None:
        return None
    layers = layers_on(sources, day)
    facts = alert_inputs.alert_facts(found, layers.places)
    near = alert_detections.near_count(sources.counts, sources.place, *first)
    values = alert_inputs.values(found, facts, near)
    values |= alert_inputs.ground_values(found, layers.ground, layers.places.grid) | late
    return {
        "at": at,
        "first_available": first[0],
        "first_lat": first[1],
        "first_lon": first[2],
        "lat": float(found["lat"].mean()),
        "lon": float(found["lon"].mean()),
        "detections": len(found["lat"]),
        "advance_m": facts["advance_m"],
        "inputs": values,
    }


def input_rows(detections: Fields, first: dict, merges: list, reads: tuple) -> list[dict]:
    """Return one row for each unit at each moment, with its inputs and no outcome.

    `reads` has the sources of the inputs and the last time of a moment, or None for no limit.
    A row keeps the positions of its detections and its event of the end of the year: the
    outcomes and the marks read them.
    """
    sources, until = reads
    seconds, rows = confidence.moment_seconds(), []
    for moment, alert, own, chosen in at_moments(detections, merges, seconds):
        at = first[alert][0] + seconds[moment] if alert in first else None
        if at is None or (until is not None and at > until):
            continue
        found = alert_detections.in_sequence(alert_detections.of_alert(detections, chosen))
        row = input_row(found, first[alert], at, sources)
        if row is None:
            continue
        newest = chosen[detections["available"][chosen] == detections["available"][chosen].max()]
        row["level"] = max(LEVELS.index(name) for name in detections["level"][newest])
        row |= {"alert": alert, "moment_h": moment, "positions": chosen}
        row["event"] = int(detections["event"][own[0]])
        row["only_inpe_goes"] = alert_detections.only_inpe_goes(detections, chosen)
        rows.append(row)
    return rows


def with_outcomes(rows: list[dict], detections: Fields, matched: tuple) -> list[dict]:
    """Return the rows with the outcomes of the map and the marks of the detections.

    `matched` has the matches and the fires of the year. `matched` in a row: the event of the
    alert at the end of the year matches a counted fire. `size_ha` is the area of the largest
    fire that the alert saw first, or 0, and `known` says that the alert is on a fire that a
    different alert saw first (`evaluation/risk.py`).
    """
    pairs, fires = matched
    fires_of = event_fires(detections, pairs, fires)
    first_link, link_fire = detection_fires(detections, pairs, fires)
    for row, mark in zip(rows, near_earlier(rows, detections), strict=True):
        spans = [link_fire[first_link[d] : first_link[d + 1]] for d in row["positions"].tolist()]
        row["own_fires"] = frozenset(np.concatenate(spans).tolist())
        row["matched"], row["near_earlier"] = bool(fires_of.get(row["event"])), mark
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
    detections, first, out = units(load_detections(store, year), raw_dir)
    until, last = None, date(year, 12, 31)
    if year in config.YEAR_ROLES:
        numbers = np.load(store_path.parent / "fires" / f"{year}.npz")["numbers"]
        fires = load_fires(store, year)
    else:
        numbers, fires, month = monitor_fires(year, raw_dir, store_path.parent, month_of_test())
        limit = min(known_until(year, month), config.RISK_TEST_UNTIL)
        until, last = limit.timestamp(), limit.date()
    sources = sources_of(store, raw_dir, year, last)
    rows = input_rows(detections, first, load_merges(store, year), (sources, until))
    matched = (match(detections, numbers, pantanal_grid(), fires), fires)
    rows = with_fronts(with_outcomes(rows, detections, matched), store, year)
    return [flat(row, year) for row in rows], out


def flat(row: dict, year: int) -> dict:
    """Return a row as one level of names: the head, the marks, the outcomes, then each input."""
    known = row | {"year": year}
    head = {name: known[name] for name in (*HEAD, *MARKS, *OUTCOMES)}
    return head | dict(sorted(row["inputs"].items()))
