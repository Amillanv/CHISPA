"""The fetch of the raw files of one source: the step that gets data from outside.

Only the modules of `sources/` talk to a source. `chispa fetch` gets the files of one source
for one year, and this module knows what each source needs for that: a year, a key, the project
of Earth Engine or a grid. A fetch only adds files to `data/raw`. It does not change the store.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from chispa import config
from chispa.evaluation import forecast_weather
from chispa.grid import layer_grid, pantanal_grid
from chispa.sources import (
    border,
    buildings,
    burnday,
    burned,
    firms,
    goes,
    inpe,
    landcover,
    monitor,
    osm,
    passes,
    protected,
    scars,
    settlements,
    weather,
)

YEAR_SOURCES = ("firms", "goes", "goes_mask", "inpe", "passes", "scars", "burnday", "landcover")
YEAR_SOURCES += ("weather", "burned", "monitor", "openmeteo")
FIXED_SOURCES = ("border", "protected", "settlements", "buildings", "osm")


def run(source: str, year: int | None, setting: Callable[[str], str]) -> list[Path]:
    """Get the raw files of one source from its origin, and return the files on disk.

    `setting` gives a key or the project of Earth Engine by its name in the file `.env`. It
    stops with an instruction if the value is absent, thus a source asks only for what it needs.
    """
    if source in YEAR_SOURCES and year is None:
        raise SystemExit("Give the year: --year 2024.")
    raw_dir = config.RAW_DIR
    if source == "firms":
        return firms.download_year(year, setting("FIRMS_API_KEY"), raw_dir)
    if source in ("inpe", "passes"):
        return {"inpe": inpe, "passes": passes}[source].download_year(year, raw_dir)
    if source in ("protected", "settlements", "buildings"):
        module = {"protected": protected, "settlements": settlements, "buildings": buildings}
        return module[source].download(setting("EE_PROJECT"), raw_dir, layer_grid())
    if source == "goes_mask":
        yesterday = datetime.now(UTC).date() - timedelta(days=1)
        return goes.download_masks(year, raw_dir, yesterday)
    if source in ("scars", "monitor", "landcover"):
        module = {"scars": scars, "monitor": monitor, "landcover": landcover}[source]
        grid = layer_grid() if source == "landcover" else pantanal_grid()
        return module.download_year(year, setting("EE_PROJECT"), raw_dir, grid)
    if source in ("burnday", "weather", "burned"):
        module = {"burnday": burnday, "weather": weather, "burned": burned}[source]
        return module.download_year(year, setting("EE_PROJECT"), raw_dir)
    if source == "openmeteo":  # The hours of IFS for the fronts of a year: the weather test.
        return forecast_weather.fetch(year, config.STORE_PATH, raw_dir)
    if source in ("border", "osm"):
        return osm.download(raw_dir) if source == "osm" else [border.download(raw_dir)]
    if year == config.GOES_GAP_START.year:
        return goes.download_gap(raw_dir)
    raise SystemExit(f"FIRMS has no known GOES gap in {year}. There is nothing to get.")
