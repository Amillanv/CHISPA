"""The row of an alert at a moment: the one place that makes it.

Each model of an alert asks a question of the form of `docs/method.md` section 7.4: for an
alert at a moment, with the inputs that we had then, what is the chance of an outcome?
`rows` makes the row of each asked moment: the facts of the alert, its marks and its inputs.
It reads the store through `alert_moments.py`, the detections through `alert_detections.py`
and the layers of the place through `alert_layers.py`. The pool of the validation and the
live step call `rows`: an alert of today gets its inputs from the code that gave the inputs of
a test. A model reads the names that it needs. The modules of this folder read no outcome and
no map of the year of an alert, they get no file from a source, and they import no model and
no module of the evaluation: a model imports them.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np

from chispa import config
from chispa.fusion.fusion import LEVELS
from chispa.grid import Grid
from chispa.inputs import alert_assets, alert_detections, alert_layers, alert_moments

FAMILIES = ("abi", "viirs", "modis", "avhrr")
COVERS = ("forest", "savanna", "wetland", "grassland", "pasture", "farming")
# Why an asked moment has no row.
NO_WEATHER = "the weather has no value at the place"


@dataclass(frozen=True)
class Layers:
    """The layers as they existed on a day: the layers of the place, the inputs of the ground
    that burned in the years before, and the layers of each group of assets."""

    places: alert_layers.Places
    ground: dict[str, np.ndarray]
    assets: alert_assets.Assets


@dataclass(frozen=True)
class Record:
    """What the rows of the alerts of a span of time read: the store of the span, the weather,
    and the raw files of the layers."""

    span: alert_moments.Span
    weather: alert_layers.Weather
    raw_dir: Path
    layers: dict  # The layers that a row asked for, by their maps (`alert_layers.maps_on`).


def layers_on(record: Record, day: date) -> Layers:
    """Return the layers as they existed on a day: the land cover and the burned ground of the
    maps of `alert_layers.maps_on`. A record keeps them for the next row with the same maps."""
    maps = alert_layers.maps_on(day)
    if maps not in record.layers:
        places = alert_layers.load_places(record.raw_dir, maps[0])
        ground = alert_layers.ground_to(record.raw_dir, maps[1])
        cells = alert_assets.group_cells(record.raw_dir, maps[0])
        assets = alert_assets.groups_of(cells, places.grid)
        record.layers[maps] = Layers(places, ground, assets)
    return record.layers[maps]


def rows(record: Record, asked: list[tuple[int, str]]) -> Iterator[tuple[int, str, dict | str]]:
    """Give (alert, moment, its row) for each asked moment of a unit of the span.

    A moment with no row has the reason in the place of the row: the alert is a part of an
    older event at the moment, or the weather has no value at its place.
    """
    for alert, moment, found in alert_moments.events_at(record.span, asked):
        if isinstance(found, int):
            yield alert, moment, alert_moments.PART_OF.format(found)
        else:
            yield alert, moment, row(record, (alert, moment), found) or NO_WEATHER


def row(record: Record, asked: tuple[int, str], positions: np.ndarray) -> dict | None:
    """Return the row of one alert at one moment: its facts, its marks and its inputs.

    `positions` has the detections of its event at the moment (`alert_moments.events_at`).
    None: the weather has no value at its place. A row has the facts of its place (`facts`)
    and of each group of assets (`alert_assets.facts`), and it keeps the positions: the
    outcomes of the pool read them.
    """
    (alert, moment), detections = asked, record.span.detections
    first = record.span.first[alert]
    found = alert_detections.of_alert(detections, positions)
    at = first[0] + alert_moments.moment_seconds()[moment]
    day = datetime.fromtimestamp(at, UTC).date()
    place = float(found["lat"].mean()), float(found["lon"].mean())
    late, days = alert_layers.late_weather_of(
        record.weather, alert_layers.weather_cell(*place), day
    )
    if late is None:
        return None
    layers = layers_on(record, day)
    facts = alert_facts(found, layers.places)
    near = alert_detections.near_count(record.span.counts, record.span.place, first[0], *first[2:])
    assets = alert_assets.facts(layers.assets, found["lat"], found["lon"])
    inputs = values(found, facts, near) | late | alert_assets.values(assets)
    inputs |= ground_values(found, layers.ground, layers.places.grid)
    made = {"alert": alert, "moment_h": moment, "at": at, "first_available": first[0]}
    made |= {"first_observed": first[1], "first_lat": first[2], "first_lon": first[3]}
    made |= {"lat": place[0], "lon": place[1], "detections": len(positions)}
    made |= marks(detections, positions, alert) | {"advance_m": facts["advance_m"]}
    made |= {"assets": assets, "facts": facts}
    return made | {"weather_open_meteo_days": days, "inputs": inputs, "positions": positions}


def marks(detections: dict, positions: np.ndarray, alert: int) -> dict:
    """Return the marks of an alert at a moment from the detections of its event: the level of
    its newest detections, whether each detection is a GOES row of INPE, and the earlier alert
    near it (`alert_detections.near_earlier`), with a yes or a no for that."""
    available = detections["available"][positions]
    newest = positions[available == available.max()]
    earlier = alert_detections.near_earlier(detections, positions, alert)
    return {
        "level": max(LEVELS.index(name) for name in detections["level"][newest]),
        "only_inpe_goes": alert_detections.only_inpe_goes(detections, positions),
        "near_earlier": earlier is not None,
        "earlier_alert": earlier,
    }


def weather_needs(span: alert_moments.Span, asked: list[tuple[int, str]]) -> tuple | None:
    """Return the weather that the rows of some asked moments read: the first day, the last
    day, and each cell of the weather grid. None: no asked moment has an event of its own.

    The fetch step reads this: it gets the days that are not on disk before the rows are made.
    """
    seconds, days, cells = alert_moments.moment_seconds(), [], set()
    for alert, moment, found in alert_moments.events_at(span, asked):
        if isinstance(found, int):
            continue
        at = span.first[alert][0] + seconds[moment]
        days.append(datetime.fromtimestamp(at, UTC).date())
        place = (span.detections[name][found].mean() for name in ("lat", "lon"))
        cells.add(alert_layers.weather_cell(*place))
    if not days:
        return None
    late = config.ALERT_WEATHER_LATE_DAYS
    first = min(days) - timedelta(days=late + max(config.ALERT_RAIN_DAYS))
    return first, max(days) - timedelta(days=late + 1), cells


def facts(
    lat: np.ndarray,
    lon: np.ndarray,
    frp_mw: np.ndarray,
    advance_m: float | None,
    layers: alert_layers.Places,
) -> dict:
    """Return the facts of an event from its detections and from the layers.

    `frp_mw` has NaN for a detection with no fire power. `advance_m` is the advance of the
    newest step, or None for no measured advance.
    """
    rows, cols = layers.grid.rows_cols(lat, lon)
    classes = layers.cover[rows, cols]
    # A cell with the class 0 has no land cover: it is not in the map. It does not count.
    groups, counts = np.unique(alert_layers.cover_groups(classes[classes > 0]), return_counts=True)
    north_km = (lat.max() - lat.min()) * 110.574
    east_km = (lon.max() - lon.min()) * 111.32 * float(np.cos(np.deg2rad(lat.mean())))
    found = {
        "detections": len(lat),
        "max_frp_mw": None if np.isnan(frp_mw).all() else float(np.nanmax(frp_mw)),
        "extent_km": float(max(north_km, east_km)),
        "advance_m": advance_m,
        "cover": str(groups[counts.argmax()]) if len(groups) else None,
        "cover_share": float(counts.max() / counts.sum()) if len(groups) else None,
        "people_near": float(layers.people_near[rows, cols].max()),
    }
    for kind, distance in layers.distance_km.items():
        at = distance[rows, cols].argmin()
        site = int(layers.nearest[kind][rows[at], cols[at]])
        found[f"{kind}_km"] = float(distance[rows[at], cols[at]])
        found[f"{kind}_name"] = layers.names.get(site)
    return found


def alert_facts(found: dict, places: alert_layers.Places) -> dict:
    """Return the facts of an alert at a moment, with the advance of its newest VIIRS step.
    `found` has the detections of its event at the moment (`alert_detections.of_alert`)."""
    advance_m = alert_detections.newest_advance(found)
    return facts(found["lat"], found["lon"], found["frp_mw"], advance_m, places)


def facts_values(found: dict, seen: dict) -> dict[str, float]:
    """Return the inputs of the model for one event at one moment.

    `found` has the facts of `facts`. `seen` has what the detections say:
    the set of sensor families, if a source gave a high confidence, the day of the year,
    the hour at the place of the first detection, and the number of detections near that
    place in the days before.
    """
    angle = 2 * np.pi * seen["day"] / 365.25
    power = found["max_frp_mw"]
    dusk, dawn = config.NIGHT_HOURS
    values = {
        "detections_log": np.log1p(found["detections"]),
        "families": len(seen["families"]),
        "has_high": float(seen["has_high"]),
        "power_log": np.log1p(power) if power is not None else 0.0,
        "no_power": float(power is None),
        "season_sin": np.sin(angle),
        "season_cos": np.cos(angle),
        "night": float(seen["local_hour"] >= dusk or seen["local_hour"] < dawn),
        "people_log": np.log1p(found["people_near"]),
        "protected_km_log": np.log1p(found["protected_km"]),
        "indigenous_km_log": np.log1p(found["indigenous_km"]),
        "near_log": np.log1p(seen["near"]),
        "extent_km_log": np.log1p(found["extent_km"]),
        "has_advance": float(found["advance_m"] is not None),
    }
    values |= {f"has_{family}": float(family in seen["families"]) for family in FAMILIES}
    values |= {f"on_{cover}": float(found["cover"] == cover) for cover in COVERS}
    return {name: float(value) for name, value in values.items()}


def values(found: dict, facts: dict, near: int) -> dict[str, float]:
    """Return the inputs of an alert at a moment that its detections and its place give.

    `facts` is the answer of `alert_facts`, and `near` the fire activity near the alert
    (`alert_detections.near_count`). `ground_values` and the weather
    (`alert_layers.late_weather_of`) give the other inputs of an alert.
    """
    row = facts_values(facts, alert_detections.seen(found, near))
    positions = np.arange(len(found["lat"]))
    return row | alert_detections.first_hours_inputs(found, positions)


def ground_values(found: dict, ground: dict[str, np.ndarray], grid: Grid) -> dict[str, float]:
    """Return the inputs of the ground that burned in the years before, at the place of an
    alert: the mean position of its detections. `ground` has each input on the layer grid."""
    spot = grid.rows_cols(found["lat"].mean(), found["lon"].mean())
    return {name: float(layer[spot]) for name, layer in ground.items()}
