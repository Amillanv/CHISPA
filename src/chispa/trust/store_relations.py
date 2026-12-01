"""The links between the tables of the store: each id names a row that exists, and each derived
row agrees with the rows that it comes from.

An event comes from its member detections. Its count, times, box, fire power and families are
simple measures of them, thus SQL makes them again with no code of the fusion. The passes and the
replay sequence need the rules of the fusion: this module does not check them. A merge points from
the event that stopped to the older event that took its detections.
"""

import sqlite3
from collections import defaultdict
from itertools import pairwise

from chispa import config
from chispa.trust.raw_manifest import FAIL, REVIEW, Finding
from chispa.trust.store_tables import LEVELS

AREA = "database"
MARGIN_DEG = config.STORE_CHECK_MARGIN_DEG  # The mean of the positions: the last bits.
IN_EVENTS = "SELECT id FROM events"
# The tables that the checks of the links read.
NEEDED = {"detections", "events", "alerts", "memberships", "merges", "stale_years"}
# (table, finding, the rows that break the link).
LINKS = [
    (
        "memberships",
        "a membership of a detection that is absent",
        "memberships m LEFT JOIN detections d ON d.id = m.detection_id WHERE d.id IS NULL",
    ),
    (
        "memberships",
        "a membership of an event that is absent",
        f"memberships WHERE event_id NOT IN ({IN_EVENTS})",
    ),
    (
        "events",
        "an event with no member",
        "events e WHERE NOT EXISTS (SELECT 1 FROM memberships m WHERE m.event_id = e.id)",
    ),
    (
        "alerts",
        "an alert of an event that is absent",
        f"alerts WHERE event_id NOT IN ({IN_EVENTS})",
    ),
    (
        "events",
        "an event with no alert",
        "events e WHERE NOT EXISTS (SELECT 1 FROM alerts a WHERE a.event_id = e.id)",
    ),
    (
        "memberships",
        "a joined event that is absent and did not stop in a merge",
        f"memberships WHERE issued_id NOT IN ({IN_EVENTS})"
        " AND issued_id NOT IN (SELECT absorbed_id FROM merges)",
    ),
    (
        "memberships",
        "a joined event that continues, and it is not the event of the detection",
        f"memberships WHERE issued_id != event_id AND issued_id IN ({IN_EVENTS})",
    ),
    (
        "merges",
        "an event that stopped in a merge, and it is still an event",
        f"merges WHERE absorbed_id IN ({IN_EVENTS})",
    ),
]
# The measures of an event from its members, in the sequence of `_measures`.
MEASURES = (
    "SELECT m.event_id, COUNT(*), MIN(d.observed_at), MAX(d.observed_at), MIN(d.available_at),"
    " MIN(d.lat), MIN(d.lon), MAX(d.lat), MAX(d.lon), MAX(d.frp_mw), AVG(d.lat), AVG(d.lon),"
    " group_concat(DISTINCT d.sensor_family), MAX(d.source_confidence = 'high')"
    " FROM memberships m JOIN detections d ON d.id = m.detection_id GROUP BY m.event_id"
)
MEASURED = ("count", "first observation", "last observation", "first availability", "south")
MEASURED += ("west", "north", "east", "highest fire power")
EVENT_RULES = (
    "an event with a centre that is not the mean of its members",
    "an event with families that its members do not give",
    "an event of one family with a level that its marks and passes do not give",
)
ALERT_RULES = (
    "an alert that does not rise above the alert before it",
    "a first alert at a time that is not the first availability of its event",
    "a last alert at a level that is not the level of its event",
)
EVENTS = (
    "SELECT id, detections, first_observed_at, last_observed_at, first_available_at, south, west,"
    " north, east, max_frp_mw, lat, lon, families, level, passes FROM events"
)


def relations(store: sqlite3.Connection) -> tuple[dict, list[Finding]]:
    """Return the count of each broken link and of each event that disagrees with its members."""
    facts, found = {}, []
    for table, text, rows in LINKS:
        facts[text] = count = store.execute(f"SELECT COUNT(*) FROM {rows}").fetchone()[0]
        if count:
            found.append(Finding(AREA, table, FAIL, f"{count} rows: {text}"))
    facts["detections with no event"], problems = _unfused(store)
    found += problems
    for name, check in (("merges", _merges), ("alerts", _alerts), ("events", _measures)):
        counts = check(store)
        facts |= counts
        found += [Finding(AREA, name, FAIL, f"{n} rows: {text}") for text, n in counts.items() if n]
    return facts, found


def _unfused(store: sqlite3.Connection) -> tuple[dict, list[Finding]]:
    """A detection with no membership: its year has a mark (stale), or a fusion is absent."""
    stale = {row[0] for row in store.execute("SELECT year FROM stale_years")}
    rows = store.execute(
        "SELECT CAST(substr(d.available_at, 1, 4) AS INTEGER), COUNT(*) FROM detections d"
        " WHERE NOT EXISTS (SELECT 1 FROM memberships m WHERE m.detection_id = d.id) GROUP BY 1"
    )
    counts, found = dict(rows), []
    for year, count in sorted(counts.items()):
        level, why = (REVIEW, "its year has a mark") if year in stale else (FAIL, "no mark")
        text = f"{count} detections available in {year} have no event: {why}"
        found.append(Finding(AREA, "detections", level, text))
    for year in sorted(stale):
        text = (
            f"the events of {year} are older than its detections: run `chispa fuse --year {year}`"
        )
        found.append(Finding(AREA, "stale_years", REVIEW, text))
    return counts, found


def _merges(store: sqlite3.Connection) -> dict[str, int]:
    """Follow each merge to the event that continues at the end: it must be an event. Each joined
    event that stopped in a merge must end at the event of its detection."""
    into = dict(store.execute("SELECT absorbed_id, into_id FROM merges"))
    events = {row[0] for row in store.execute("SELECT id FROM events")}
    lost = sum(_end(into, start) not in events for start in into.values())
    joined = store.execute(
        "SELECT issued_id, event_id, COUNT(*) FROM memberships GROUP BY issued_id, event_id"
    )
    wrong = sum(n for issued, event, n in joined if issued in into and _end(into, issued) != event)
    repeated = store.execute(
        "SELECT COUNT(*) - COUNT(DISTINCT absorbed_id) FROM merges"
    ).fetchone()[0]
    return {
        "a merge into an event that is not an event at the end": lost,
        "a joined event that stopped, and its merges end at another event": wrong,
        "an event that stopped in two merges": repeated,
    }


def _end(into: dict[int, int], start: int) -> int:
    """Return the event at the end of the merges from an event. Each step goes to a lower id:
    the count of steps stops a loop that a defect could make."""
    end = start
    for _ in range(len(into) + 1):
        if end not in into:
            break
        end = into[end]
    return end


def _alerts(store: sqlite3.Connection) -> dict[str, int]:
    """The alerts of an event: each a higher level than the one before it, the first at the first
    availability of the event, and the last at the level of the event."""
    rank = {level: number for number, level in enumerate(LEVELS)}
    events = {
        event: (first, rank.get(level, -1))
        for event, first, level in store.execute("SELECT id, first_available_at, level FROM events")
    }
    by_event = defaultdict(list)
    for event, at, level in store.execute("SELECT event_id, at, level FROM alerts"):
        by_event[event].append((at, rank.get(level, -1)))
    counts = dict.fromkeys(ALERT_RULES, 0)
    for event, rises in by_event.items():
        rises.sort()
        steps = [level for _, level in rises]
        counts[ALERT_RULES[0]] += sum(after <= before for before, after in pairwise(steps))
        if event in events:
            first, level = events[event]
            counts[ALERT_RULES[1]] += rises[0][0] != first
            counts[ALERT_RULES[2]] += steps[-1] != level
    return counts


def _measures(store: sqlite3.Connection) -> dict[str, int]:
    """Compare each event with the measures of its member detections."""
    measured = {row[0]: row[1:] for row in store.execute(MEASURES)}
    counts = {f"an event with a {name} that its members do not give": 0 for name in MEASURED}
    counts |= dict.fromkeys(EVENT_RULES, 0)
    for event, *have in store.execute(EVENTS):
        if event not in measured:
            continue  # An event with no member: a broken link above.
        *exact, lat, lon, families, high = measured[event]
        for name, value, want in zip(MEASURED, have[:9], exact, strict=True):
            counts[f"an event with a {name} that its members do not give"] += value != want
        far = abs(have[9] - lat) > MARGIN_DEG or abs(have[10] - lon) > MARGIN_DEG
        counts[EVENT_RULES[0]] += far
        counts[EVENT_RULES[1]] += have[11].split("+") != sorted(str(families).split(","))
        level, passes = have[12], have[13]
        low = not high and passes < 2  # One family: LOW needs no high mark and one pass.
        counts[EVENT_RULES[2]] += "+" not in have[11] and (level == "LOW") != low
    return counts
