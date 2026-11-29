"""The inputs of an alert at a moment: the one place that makes them.

Each model of an alert asks a question of the form of `docs/method.md` section 7.4: for an
alert at a moment, with the inputs that we had then, what is the chance of an outcome?
This module makes those inputs from the detections of the event of the alert at the moment
(`alert_detections.py`) and from the layers of its place (`alert_layers.py`). The validation
of a recorded year and the live answer call the same functions. Thus an alert of today gets
its inputs from the code that gave the inputs of a test. A model reads the names that it
needs. The three modules read no outcome and no map of the year of an alert, and they import
no model and no module of the evaluation: a model imports them.
"""

from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np

from chispa import config
from chispa.grid import Grid
from chispa.inputs import alert_detections, alert_layers

FAMILIES = ("abi", "viirs", "modis", "avhrr")
COVERS = ("forest", "savanna", "wetland", "grassland", "pasture", "farming")


@dataclass(frozen=True)
class Layers:
    """What the inputs of the alerts of one year read: the layers of the place, the border of
    the biome, and the inputs of the ground that burned in the years before."""

    places: alert_layers.Places
    rings: list[np.ndarray]
    ground: dict[str, np.ndarray]

    def in_biome(self, lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
        """Return True for each position in the biome, by the rule of the evaluation: the
        pixel of the scar grid that holds the position has its centre in the border."""
        return alert_layers.in_region(self.rings, lat, lon)


def load_layers(raw_dir: Path, year: int) -> Layers:
    """Return the layers for the alerts of one year: the year of their first detection, also
    for a moment in January of the next year. The evaluation gives an alert the layers of the
    year of the alert."""
    places = alert_layers.load_places(raw_dir, alert_layers.cover_year(year))
    rings = alert_layers.region_rings(raw_dir)
    return Layers(places, rings, alert_layers.ground_before(raw_dir, year))


def layers_on(raw_dir: Path, day: date) -> Layers:
    """Return the layers as they existed on a day: the land cover and the burned ground of
    the maps of `alert_layers.maps_on`. The pool of the validation reads these layers. The live
    answer reads them when its models learn from the pool (`PLAN.md`, step P3)."""
    cover, newest = alert_layers.maps_on(day)
    places = alert_layers.load_places(raw_dir, cover)
    return Layers(
        places, alert_layers.region_rings(raw_dir), alert_layers.ground_to(raw_dir, newest)
    )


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
    (`alert_detections.near_before` or `near_count`). `ground_values` and the weather
    (`alert_layers.late_weather_inputs`) give the other inputs of an alert.
    """
    row = facts_values(facts, alert_detections.seen(found, near))
    positions = np.arange(len(found["lat"]))
    return row | alert_detections.first_hours_inputs(found, positions)


def ground_values(found: dict, ground: dict[str, np.ndarray], grid: Grid) -> dict[str, float]:
    """Return the inputs of the ground that burned in the years before, at the place of an
    alert: the mean position of its detections. `ground` has each input on the layer grid."""
    spot = grid.rows_cols(found["lat"].mean(), found["lon"].mean())
    return {name: float(layer[spot]) for name, layer in ground.items()}
