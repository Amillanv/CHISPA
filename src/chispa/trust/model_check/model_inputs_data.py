"""What the check T2 reads for one pool row, and its second inputs (`model_inputs.py`).

From a copy of the store (read only): the issued ids of the event of the alert at the moment (the
merges at or before it), their detections available at or before the moment, and the detections
of the days before the first detection near it, each in the region (the centre of its scar pixel
in the border, the reading of Phase 3). From `raw/` beside the store: the land cover map and the
burned maps of the years that the rules of the protocol give for the day of the moment, and the
ERA5-Land days of the weather cell. `independent/inputs.py` makes each input from them.
"""

import math
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np

from chispa import config
from chispa.trust import store_fires
from chispa.trust.independent import fires as fire_reader
from chispa.trust.independent import inputs as second
from chispa.trust.store_tables import connect

COLUMNS = """d.sensor_family, d.platform, d.source, CAST(strftime('%s', d.observed_at) AS INTEGER),
CAST(strftime('%s', d.available_at) AS INTEGER), d.lat, d.lon, d.frp_mw,
d.source_confidence = 'high' FROM detections d JOIN memberships m ON m.detection_id = d.id"""
NAMES = ("family", "platform", "source", "observed", "available", "lat", "lon", "frp_mw", "high")
EVENT = f"SELECT {COLUMNS} WHERE m.issued_id IN ({{}}) AND d.available_at <= ?"
NEAR = f"""SELECT {COLUMNS} WHERE d.available_at >= ? AND d.available_at < ?
AND d.lat BETWEEN ? AND ? AND d.lon BETWEEN ? AND ?"""
MERGES = "SELECT CAST(strftime('%s', at) AS INTEGER), absorbed_id, into_id FROM merges"
WEATHER = ("rain_mm", "wind_kmh", "vpd_kpa")


def text(seconds: float) -> str:
    """Return a time in the text form of the store: UTC, in whole seconds."""
    return datetime.fromtimestamp(seconds, UTC).isoformat(timespec="seconds")


class Sources:
    """The store, the maps and the weather that the rows of one run of T2 read."""

    def __init__(self, store: Path, spec: dict) -> None:
        self.db, self.raw, self.spec = connect(store), store.parent / "raw", spec
        self.groups = second.Groups(self.db.execute(MERGES).fetchall())
        self.rings = fire_reader.read_border(self.raw / "border" / "pantanal.geojson")
        self.fine = store_fires.grids()[0]
        west, north, pixel, width, height = self.fine
        size = config.LAYER_CELLS  # The layer grid: squares of scar pixels from the same corner.
        self.layer = (west, north, pixel * size, -(-width // size), -(-height // size))
        west, south, _, north = config.PANTANAL_BOX
        step = config.WEATHER_PIXEL_DEG  # The weather grid: a cell centre at the box edge.
        self.weather_grid = (west - step / 2, north + step / 2, step)
        self.files: dict[Path, object] = {}

    def second(self, row: dict) -> tuple[str, object]:
        """Return ("values", the second inputs), ("skip", why) or ("fail", why) for a pool row."""
        alert, at = int(row["alert"]), int(row["at"])
        self.groups.advance(at)
        if (root := self.groups.root(alert)) != alert:
            return "fail", f"the alert is a part of the event {root} at the moment"
        marks = ",".join("?" * len(ids := self.groups.ids(alert)))
        found = self.inside(self.db.execute(EVENT.format(marks), (*ids, text(at))).fetchall())
        if not len(found["lat"]):
            return "fail", "the event has no detection in the region at the moment"
        values = second.event_inputs(second.in_sequence(found), self.spec["event"])
        place = float(found["lat"].mean()), float(found["lon"].mean())
        values |= {"detections": float(len(found["lat"])), "lat": place[0], "lon": place[1]}
        values["near_log"] = self.near(row)
        day = datetime.fromtimestamp(at, UTC).date()
        weather = self.weather(place, day)
        if weather is None:
            return "skip", "a row reads a weather day after the newest ERA5-Land month"
        return "values", values | weather | self.layers(found, place, day)

    def inside(self, rows: list[tuple]) -> dict[str, np.ndarray]:
        """Return the detections of some rows of the store that are in the region."""
        columns = list(zip(*rows, strict=True)) or [()] * len(NAMES)
        found = {name: np.array(values) for name, values in zip(NAMES, columns, strict=True)}
        found["frp_mw"] = np.array([np.nan if v is None else v for v in found["frp_mw"]], float)
        found["high"] = np.array([bool(v) for v in found["high"]], bool)
        for name in ("observed", "available", "lat", "lon"):
            found[name] = found[name].astype(float)
        west, north, pixel = self.fine[:3]
        rows, cols = (
            np.floor((north - found["lat"]) / pixel),
            np.floor((found["lon"] - west) / pixel),
        )
        keep = fire_reader.in_border(*fire_reader.centres(rows, cols, self.fine), self.rings)
        return {name: values[keep] for name, values in found.items()}

    def near(self, row: dict) -> float:
        """Return `near_log` from the detections of the days before the first detection."""
        rules, first = self.spec["near"], float(row["first_available"])
        lat, lon, day = float(row["first_lat"]), float(row["first_lon"]), first // 86_400 * 86_400
        reach = 2 * rules["cell_deg"]  # More than the cell of the first and the cells around it.
        bounds = (text(day - rules["days"] * 86_400), text(day), lat - reach, lat + reach)
        found = self.inside(self.db.execute(NEAR, (*bounds, lon - reach, lon + reach)).fetchall())
        return second.near(found, (first, lat, lon), rules)

    def layers(self, found: dict, place: tuple[float, float], day: date) -> dict[str, float]:
        """Return the land cover and burned inputs from the maps of the rules for a day."""
        cover, burned = self.spec["cover"], self.spec["burned"]
        cover_year = min(day.year - cover["years_before"], cover["last_year"])
        newest = day.year - (1 if day.month >= burned["from_month"] else 2)
        classes = self.map("landcover", cover_year)[self.cells(found["lat"], found["lon"])]
        values = second.cover_inputs(classes, cover["groups"], cover["covers"])
        spot = self.cells(np.array([place[0]]), np.array([place[1]]))
        years = range(newest - burned["years"] + 1, newest + 1)
        side = burned["near_cells"]
        window = np.stack([_window(self.map("burned", year), spot, side) for year in years])
        return values | second.burned_inputs(window, burned)

    def cells(self, lat: np.ndarray, lon: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        west, north, pixel = self.layer[:3]
        return np.floor((north - lat) / pixel).astype(int), np.floor((lon - west) / pixel).astype(
            int
        )

    def map(self, kind: str, year: int) -> np.ndarray:
        """Return a map of the layer grid: the land cover class, or the burned share (float32)."""
        path = self.raw / kind / f"{year}.npz"
        if path not in self.files:
            data = np.load(path)
            found = (
                data["cover"] if kind == "landcover" else data["percent"].astype(np.float32) / 100
            )
            if found.shape != (self.layer[4], self.layer[3]):
                raise ValueError(f"The map {kind} {year} is not on the layer grid of the check.")
            self.files[path] = found
        return self.files[path]

    def weather(self, place: tuple[float, float], day: date) -> dict[str, float] | None:
        """Return the weather inputs of a cell for the day of a moment, or None if a day that the
        inputs read is not in the ERA5-Land months on disk."""
        rules = self.spec["weather"]
        first = day - timedelta(days=rules["late_days"] + max(rules["rain_days"]))
        start = date(first.year, first.month, 1)
        last = day - timedelta(days=rules["late_days"] + 1)
        row, col = self.weather_cell(place)
        series, month = {name: [] for name in WEATHER}, start
        while month <= last:
            path = self.raw / "weather" / str(month.year) / f"{month.month:02d}.npz"
            if not path.exists():
                return None
            for name in WEATHER:
                series[name].append(self.load(path)[name][:, row, col])
            month = date(month.year + month.month // 12, month.month % 12 + 1, 1)
        days = {name: np.concatenate(parts) for name, parts in series.items()}
        return second.weather_inputs(days, (day - start).days, rules)

    def weather_cell(self, place: tuple[float, float]) -> tuple[int, int]:
        """Return the cell of the weather grid of a place: the floor of the quotient, as the grid
        of the code (a floor division can give the cell before when the quotient is whole)."""
        west, north, step = self.weather_grid
        return math.floor((north - place[0]) / step), math.floor((place[1] - west) / step)

    def load(self, path: Path) -> object:
        if path not in self.files:
            self.files[path] = dict(np.load(path))
        return self.files[path]


def _window(layer: np.ndarray, spot: tuple, side: int) -> np.ndarray:
    """Return the square of cells with a spot at its centre, with 0 for the cells off the grid."""
    half, row, col = side // 2, int(spot[0][0]), int(spot[1][0])
    found = np.zeros((side, side), dtype=layer.dtype)
    top, left = row - half, col - half
    rows = slice(max(top, 0), min(top + side, layer.shape[0]))
    cols = slice(max(left, 0), min(left + side, layer.shape[1]))
    found[rows.start - top : rows.stop - top, cols.start - left : cols.stop - left] = layer[
        rows, cols
    ]
    return found
