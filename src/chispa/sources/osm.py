"""Roads, power lines and named places from OpenStreetMap, for the measure of what fires reached.

A fire can reach a road, a power line, a farm, a lodge or an airstrip. No other layer has them.
We ask the Overpass API for each kind in the Pantanal box and keep each answer as a raw file.
`read` puts each kind on the layer grid: a cell is True if a line goes through it or a point is
in it. `docs/sources.md` section 8.23 gives the checked facts and the terms.
"""

import json
import time
from pathlib import Path

import numpy as np
import requests

from chispa import config
from chispa.grid import Grid

URL = "https://overpass-api.de/api/interpreter"
# The Overpass filter of each kind, and the form of the answer: the line, or one centre point.
KINDS = {
    "main_roads": (
        'way["highway"~"^(motorway|trunk|primary|secondary|tertiary)(_link)?$"]',
        "geom",
    ),
    "rural_roads": ('way["highway"~"^(unclassified|track)$"]', "geom"),
    "power_lines": ('way["power"~"^(line|minor_line)$"]', "geom"),
    "places": ('node["place"~"^(city|town|village|hamlet|isolated_dwelling|farm)$"]', "center"),
    "farmyards": ('nwr["landuse"="farmyard"]', "center"),
    "lodges": ('nwr["tourism"~"^(hotel|guest_house|hostel|camp_site|chalet|motel)$"]', "center"),
    "airstrips": ('nwr["aeroway"~"^(aerodrome|airstrip)$"]', "center"),
}
# The server asks each client to wait after these answers (`docs/sources.md` section 8.23).
BUSY = (429, 502, 503, 504)


def download(raw_dir: Path) -> list[Path]:
    """Save the answer of each kind that is not on disk, and return the paths of all kinds."""
    west, south, east, north = config.PANTANAL_BOX
    folder = raw_dir / "osm"
    folder.mkdir(parents=True, exist_ok=True)
    for kind, (selection, form) in KINDS.items():
        path = folder / f"{kind}.json"
        if path.exists():
            continue
        query = f"[out:json][timeout:{config.OSM_TIMEOUT_S}][bbox:{south},{west},{north},{east}];"
        text = _ask(f"{query}{selection};out {form};")
        _elements(json.loads(text), kind)  # A short answer stops here, before it is a raw file.
        part = path.with_suffix(".part")
        part.write_bytes(text)
        part.replace(path)
    return [folder / f"{kind}.json" for kind in KINDS]


def _ask(query: str) -> bytes:
    """Return the answer to one query. A busy server gets the query again after a pause."""
    for attempt in range(1, config.OSM_TRIES + 1):
        # The server needs a name for the client. It is not a person.
        answer = requests.post(
            URL,
            data={"data": query},
            headers={"User-Agent": "chispa"},
            timeout=config.OSM_TIMEOUT_S + 60,
        )
        if answer.status_code not in BUSY or attempt == config.OSM_TRIES:
            answer.raise_for_status()
            return answer.content
        time.sleep(config.OSM_PAUSE_S)
    raise RuntimeError("The Overpass API gave no answer. Run `chispa fetch osm` again later.")


def _elements(answer: dict, kind: str) -> list[dict]:
    """Return the elements of an answer. Stop if the server did not complete the query."""
    # A query that is too long gets an answer with a part of the elements and a remark.
    if "remark" in answer or "elements" not in answer:
        remark = answer.get("remark", "no elements")
        raise RuntimeError(f"The OSM answer for {kind} is not complete: {remark}. Fetch it again.")
    return answer["elements"]


def read(raw_dir: Path, grid: Grid) -> dict[str, np.ndarray]:
    """Return, for each kind, the cells of the grid that hold a line or a point of that kind."""
    cells = {}
    for kind in KINDS:
        path = raw_dir / "osm" / f"{kind}.json"
        if not path.exists():
            raise RuntimeError("Run `chispa fetch osm` first.")
        elements = _elements(json.loads(path.read_text()), kind)
        cells[kind] = on_grid(positions(elements, grid.pixel_deg / 3), grid)
    return cells


def positions(elements: list[dict], step_deg: float) -> np.ndarray:
    """Return lat, lon rows: each point, each centre, and points along each line.

    Two points of a line are not farther apart than `step_deg`. Thus a line marks each cell
    that it goes through.
    """
    found = [np.empty((0, 2))]
    for element in elements:
        if "geometry" in element:
            line = np.array([[point["lat"], point["lon"]] for point in element["geometry"]])
            found.append(_along(line, step_deg))
        elif "center" in element:
            found.append(np.array([[element["center"]["lat"], element["center"]["lon"]]]))
        elif "lat" in element:
            found.append(np.array([[element["lat"], element["lon"]]]))
    return np.concatenate(found)


def _along(line: np.ndarray, step_deg: float) -> np.ndarray:
    """Return points along a line, with no gap larger than `step_deg`."""
    if len(line) < 2:
        return line
    start, end = line[:-1], line[1:]
    steps = np.maximum(np.ceil(np.abs(end - start).max(axis=1) / step_deg), 1).astype(int)
    segment = np.repeat(np.arange(len(start)), steps)
    share = (np.arange(steps.sum()) - np.repeat(np.cumsum(steps) - steps, steps)) / steps[segment]
    points = start[segment] + share[:, None] * (end[segment] - start[segment])
    return np.concatenate([points, line[-1:]])


def on_grid(points: np.ndarray, grid: Grid) -> np.ndarray:
    """Return a grid that is True in each cell with a point. A point off the grid does not count."""
    cells = np.zeros((grid.height, grid.width), dtype=bool)
    rows, cols = grid.rows_cols(points[:, 0], points[:, 1])
    inside = (rows >= 0) & (rows < grid.height) & (cols >= 0) & (cols < grid.width)
    cells[rows[inside], cols[inside]] = True
    return cells
