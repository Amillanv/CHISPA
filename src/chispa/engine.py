"""One pass of the engine: from the live logs to the answers, with a log row for each step.

The poller records each new detection (`sources/live.py`). A pass of the engine does the rest with
no person, in this sequence: it puts the live logs into the store, it makes the events again, it
makes the growth forecast of each new look, it makes the answer file of each alert with a new
moment, and it looks for the outcomes that came. A pass fits no model: `chispa fit` does that.
Each step returns one line, and each step writes a row in a log file. A step that fails does not
stop the steps that do not need it: its line says why, and the next pass does it again.
"""

import sqlite3
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from chispa import config
from chispa.answers import alert_answers, forecast_live
from chispa.evaluation import monitor_fires, pool_rows
from chispa.fusion.build import add_live
from chispa.fusion.fusion import LEVELS, fuse
from chispa.fusion.store import (
    clear_stale,
    open_store,
    read_detections,
    replace_fusion,
    stale_years,
)
from chispa.inputs import pool
from chispa.sources import monitor, polls

# The steps that the later steps need: with no store or no events, a pass stops.
NEEDED = ("store", "events")
FAILED = (RuntimeError, OSError, ValueError, sqlite3.Error)


def fuse_year(store: sqlite3.Connection, year: int) -> str:
    """Replay the detections that became available in one year, save the events, and return
    one line with their counts."""
    start, end = datetime(year, 1, 1, tzinfo=UTC), datetime(year + 1, 1, 1, tzinfo=UTC)
    # An event id is the year, then a number. Thus the ids of two years do not collide.
    first_id = year * config.EVENT_IDS_OF_A_YEAR
    fusion = fuse(read_detections(store, start, end), first_id)
    replace_fusion(store, (first_id, first_id + config.EVENT_IDS_OF_A_YEAR), fusion)
    events, _, memberships, merges = fusion
    levels = {level: sum(event.level == level for event in events) for level in LEVELS}
    issued = len(events) + len(merges)
    return (
        f"{year}: {len(memberships)} detections, {issued} alerts, {len(events)} events, {levels}."
    )


def store_step(now: datetime, project: str | None) -> str:
    """Put the new rows of the live logs into the store."""
    new, rejected = add_live(config.RAW_DIR, open_store(config.STORE_PATH))
    return f"store: {new} new detections, {rejected} rows rejected."


def events_step(now: datetime, project: str | None) -> str:
    """Make the events again for each year with a mark: its events are older than its
    detections. In January a log of December can get a row: then the year before has a mark
    also. The mark of a year goes only after its fusion: a pass that stops makes it again."""
    store, lines = open_store(config.STORE_PATH), []
    for year in stale_years(store):
        lines.append(fuse_year(store, year))
        clear_stale(store, year)
    return "events: " + (" ".join(lines) if lines else "no new detection, no change.")


def poller_step(now: datetime, project: str | None) -> str:
    """Say if the poller is late: the answers of a pass are then older than they look."""
    status = polls.status(config.RAW_DIR, now)
    newest = status["complete_pass_at"] or "no pass"
    if status["late_at"] is None or now > datetime.fromisoformat(status["late_at"]):
        return f"poller: LATE. The newest pass with no failure: {newest}. Do a check of the poller."
    return f"poller: the newest pass with no failure: {newest}."


def forecast_step(now: datetime, project: str | None) -> str:
    """Make the growth forecast of each new look."""
    return forecast_live.update(config.STORE_PATH, config.RAW_DIR, now)


def answers_step(now: datetime, project: str | None) -> str:
    """Make the answer file of each alert with a new moment."""
    return alert_answers.update(config.STORE_PATH, config.RAW_DIR, now, project)


def outcomes_step(now: datetime, project: str | None) -> str:
    """Look for a new month of the Monitor map, one time in some hours (`config.py`). With a
    new month, make the rows after the time of the test again: the factor of the confidence
    reads their outcomes. An outcome is known some weeks after an alert, thus this step does
    not run in each pass."""
    last = newest_row(now, "outcomes", "outcomes: the map")
    if last and now - last < timedelta(hours=config.OUTCOMES_CHECK_HOURS):
        return "outcomes: not due."
    if not project:
        return "outcomes: no look. Add EE_PROJECT to the file .env for the Monitor map."
    year = config.POOL_MONITOR_YEAR
    before = monitor.months_on_disk(year, config.RAW_DIR)
    monitor_fires.pull_maps(now, config.RAW_DIR, project)
    month = monitor.months_on_disk(year, config.RAW_DIR)
    if month == before:
        return f"outcomes: the map of {year} has the months to {month}, no new month."
    rows, _ = pool_rows.year_rows(year, config.STORE_PATH, config.RAW_DIR, after=True)
    pool.write_after(rows, config.POOL_DIR, year)
    count = f"{len(rows)} rows after the time of the test have an outcome"
    return f"outcomes: the map of {year} has the month {month} now, and {count}."


STEPS: dict[str, Callable] = {
    "store": store_step,
    "events": events_step,
    "poller": poller_step,
    "forecast": forecast_step,
    "answers": answers_step,
    "outcomes": outcomes_step,
}


def log_rows(now: datetime) -> list[dict]:
    """Return the rows of the log of the day of a time and of the day before it. The log has
    one file for each day (UTC), and it is the memory of the engine: it has no other state."""
    days = (now.date() - timedelta(days=1), now.date())
    return [row for day in days for row in polls.read_rows(config.ENGINE_LOG_DIR / f"{day}.csv")]


def newest_row(now: datetime, step: str, start: str) -> datetime | None:
    """Return the time of the newest pass with a row of one step whose result starts with some
    words, in the log of the two last days, or None."""
    times = [
        row["pass_at"]
        for row in log_rows(now)
        if row["step"] == step and row["result"].startswith(start)
    ]
    return datetime.fromisoformat(times[-1]) if times else None


def run(now: datetime, project: str | None) -> list[str]:
    """Do one pass, and return the line of each step. `project` is the project of Earth Engine,
    or None: then a step gets no file from it."""
    lines, rows = [], []
    for name, step in STEPS.items():
        start = time.monotonic()
        try:
            line = step(now, project)
        except FAILED as error:
            line = f"{name}: failed. {error}"
        seconds = round(time.monotonic() - start, 1)
        rows.append({"pass_at": now.isoformat(timespec="seconds"), "step": name})
        rows[-1] |= {"seconds": seconds, "result": line}
        lines.append(line)
        if line.startswith(f"{name}: failed") and name in NEEDED:
            break
    polls.append_rows(config.ENGINE_LOG_DIR / f"{now.date()}.csv", rows)
    return lines
