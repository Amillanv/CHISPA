"""The fires of a year with no annual map, from the Monitor map, and the months of that map.

The annual map of a year comes in the next year. The Monitor map comes some weeks after each
month. This module makes the fires of such a year from the Monitor map, with the rule of the
annual map: the pool reads them as the outcomes of its rows (`pool_rows.py`). It also says to
which time an outcome is known, and it gets each new month of the map: the outcome of a live
alert comes with a later month. `docs/method.md` section 11.25 gives the rules.
"""

import calendar
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np

from chispa import config, fires
from chispa.evaluation.inputs import fire_fields
from chispa.evaluation.match import Fields
from chispa.grid import pantanal_grid
from chispa.sources import border, burnday, monitor, scars


def monitor_fires(
    year: int, raw_dir: Path, data_dir: Path, last: int | None = None
) -> tuple[np.ndarray, Fields, int]:
    """Return the fire grid and the fires of one year from the Monitor map, and its last month.

    The rule for a fire is that of the annual map (`fires.py`). The step needs some gigabytes
    of memory and some minutes, thus its result is a file, as the fire grid of the annual map.
    With `last`, the map is as it was when that month came: it has no later month, and it has
    the burn days of the months before that month only. The burn day product comes
    approximately one month later than the map (`docs/sources.md` sections 8.9 and 8.18).
    Thus the name of the file also has the months of the burn days that it read: when the
    burn days of one more month come, the fires are made again.
    """
    grid = pantanal_grid()
    months, newest = monitor.read_year(year, raw_dir, grid, last)
    name = f"{year}-{newest:02d}"
    if last:
        name = f"{year}-{last:02d}-replay-b{burn_day_months(year, last, raw_dir):02d}"
    path = data_dir / "fires_monitor" / f"{name}.npz"
    if not path.exists():
        days, coarse = burnday.read_year(year, raw_dir), burnday.burnday_grid()
        if last:
            months[months > last] = 0
            days[last - 1 :] = 0
        rings = border.read_rings(raw_dir / "border" / "pantanal.geojson")
        months *= border.rasterize(rings, grid)
        found, numbers = fires.find_fires(months, scars.find_scars(months), grid, days, coarse)
        fields = fire_fields(found, year)
        del fields["year"]
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(path, numbers=numbers, **fields)
    saved = np.load(path)
    fields = {name: saved[name] for name in saved.files if name != "numbers"} | {"year": year}
    return saved["numbers"], fields, last or newest


def burn_day_months(year: int, last: int, raw_dir: Path) -> int:
    """Return how many months of burn days the fires of a map to the month `last` read: the
    months on disk, and not more than the months before the last month."""
    return min(burnday.months_on_disk(year, raw_dir), last - 1)


def known_until(year: int, last_month: int) -> datetime:
    """Return the last time of a moment whose outcome the map can have.

    An outcome is known the delay of the recalibration after the moment of its alert, and the
    map ends with the last day of its last month.
    """
    end = date(year, last_month, calendar.monthrange(year, last_month)[1]) + timedelta(days=1)
    start_of_next = datetime(end.year, end.month, end.day, tzinfo=UTC)
    return start_of_next - timedelta(days=config.RISK_RECALIBRATION_DELAY_DAYS)


def month_of_test() -> int:
    """Return the last month of the Monitor map in the test: the month whose end is the delay
    of the recalibration after the last moment of a test alert (`config.RISK_TEST_UNTIL`)."""
    end = config.RISK_TEST_UNTIL + timedelta(days=config.RISK_RECALIBRATION_DELAY_DAYS)
    return (end - timedelta(days=1)).month


def outcome_years(now: datetime) -> range:
    """Return each year with an older alert that the factor of an answer can read.

    An answer can be for a moment of some days before now, and its window starts some days
    before that moment (`config.py`). In January that is a third year.
    """
    days = config.RISK_LIVE_DAYS + config.RISK_RECALIBRATION_WINDOW_DAYS
    return range((now - timedelta(days=days)).year, now.year + 1)


def map_months(now: datetime, raw_dir: Path) -> dict[int, int]:
    """Return the last month of the saved Monitor map at a time, for each year of the known
    outcomes. A year with no month in the map at that time is not in the answer."""
    found = {}
    for year in outcome_years(now):
        if monitor.months_on_disk(year, raw_dir):
            came = monitor.read_published(year, raw_dir)
            months = [month for month, time in came.items() if time <= now]
            if months:
                found[year] = max(months)
    return found


def pull_maps(now: datetime, raw_dir: Path, project: str) -> None:
    """Get each new month of the Monitor map and of the burn days."""
    newest = monitor.image_times(project)
    for year in outcome_years(now):
        has = max((m for m in range(1, 13) if f"brazil-{year}-{m}" in newest), default=0)
        if has > monitor.months_on_disk(year, raw_dir):
            monitor.download_year(year, project, raw_dir, pantanal_grid())
        if has:
            burnday.download_year(year, project, raw_dir)
