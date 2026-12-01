"""Tests of the second fusion of `chispa fusion-check` (`trust/independent/events.py`).

Each case X1 to X10 of the plan of Phase 3 is small: a person can calculate its answer on paper.
The reading of the code must also give what the fusion of `fusion/` gives, on the same cases and
on random detections. The frozen written reading differs only where a written rule has two
readings. No test reads `data/`.
"""

import math
import random
from datetime import UTC, datetime

import pytest

from chispa.fusion import fusion
from chispa.models import Detection
from chispa.trust.fusion_events import rules
from chispa.trust.independent import events
from chispa.trust.independent.events import CODE, WRITTEN, Fusion
from tests.test_layers import SRC, imports_of

T0 = int(datetime(2024, 8, 15, 5, 0, tzinfo=UTC).timestamp())
H, M = 3600, 60
PLACE = (-17.5, -57.5)
VIIRS = ("viirs", "NOAA20", "firms")
GOES = ("abi", "GOES16", "noaa")


def one(kind: tuple, observed: int, available: int, lat: float = PLACE[0], **more) -> tuple:
    """A detection of the second fusion: times in seconds after T0."""
    footprint = more.get("footprint", 200.0 if kind[0] != "abi" else 1250.0)
    return (*kind, T0 + observed, T0 + available, lat, more.get("lon", PLACE[1]), footprint,
            more.get("high", False))  # fmt: skip


def replay(detections: list[tuple], reading: dict) -> dict:
    found = Fusion(rules(), reading)
    for index, detection in enumerate(detections):
        found.add(index, detection)
    return found.result()


def by_code(detections: list[tuple]) -> tuple:
    """The fusion of `fusion/` on the same detections, with the event ids of the second fusion."""
    records = []
    for index, (family, platform, source, seen, had, lat, lon, size, high) in enumerate(detections):
        times = (_time(seen), _time(had))
        confidence = "high" if high else "nominal"
        record = Detection(source, family, platform, *times, lat, lon, size, None, confidence, True)
        records.append((index, record))
    return fusion.fuse(records, 0)


def _time(seconds: int) -> datetime:
    return datetime.fromtimestamp(seconds, UTC)


def same_as_code(detections: list[tuple]) -> None:
    """The reading of the code gives each membership, merge, alert and event of the code."""
    mine = replay(detections, CODE)
    found_events, alerts, memberships, merges = by_code(detections)
    levels = events.LEVELS
    assert memberships == [
        (index, final, levels[level], issued)
        for index, (final, level, issued) in enumerate(
            zip(mine["final"], mine["levels"], mine["issued"], strict=True)
        )
    ]
    assert [(int(at.timestamp()), stops, goes) for at, stops, goes in merges] == mine["merges"]
    assert [(a.event_id, int(a.at.timestamp()), a.level, a.families, a.passes) for a in alerts] == [
        (event, at, levels[level], fam, passes)
        for event, at, level, fam, passes, _ in mine["rises"]
    ]
    assert {e.id: (e.families, e.passes, e.level) for e in found_events} == {
        number: (fam, passes, levels[level])
        for number, (fam, passes, level) in mine["events"].items()
    }


def test_x1_x2_the_cells_of_a_centre_on_a_cell_edge_with_negative_degrees():
    # Footprint 1 m and margin 500 m: 501 / 110 574 = 0.004531 degrees of latitude on each side.
    found = events.cells(-17.5, -57.5, 1.0, rules())
    assert sorted({row for row, _ in found}) == [-3501, -3500]
    assert found == fusion._cells(Detection("firms", "viirs", "N", _time(T0), _time(T0), -17.5,
                                            -57.5, 1.0, None, "nominal", True))  # fmt: skip
    d_lon = 501 / (111_320 * math.cos(math.radians(-17.5)))
    assert sorted({col for _, col in found}) == list(
        range(math.floor((-57.5 - d_lon) / 0.005), math.floor((-57.5 + d_lon) / 0.005) + 1)
    )


def test_x3_the_end_of_the_window_joins_and_one_second_more_does_not():
    detections = [one(VIIRS, 0, 3 * H), one(VIIRS, 24 * H, 27 * H), one(VIIRS, 48 * H + 1, 52 * H)]
    for reading in (CODE, WRITTEN):
        found = replay(detections, reading)
        assert found["final"] == [0, 0, 1]
        assert found["counts"]["joins that need the end of the window"] == 1
    same_as_code(detections)


def test_x4_x5_a_cell_keeps_the_newest_time_in_the_code_and_the_last_time_as_written():
    # Event 0 at 0 h; event 1 at 30 h; an older row (1 h) comes late: event 2. Then a row at 29 h:
    # the code reads the cell time 30 h (of event 1) and joins event 2, whose own row is 28 h away.
    detections = [
        one(VIIRS, 0, 3 * H),
        one(VIIRS, 30 * H, 33 * H),
        one(VIIRS, 1 * H, 40 * H),
        one(VIIRS, 29 * H, 41 * H),
    ]
    assert replay(detections, CODE)["final"] == [0, 1, 2, 2]
    assert replay(detections, WRITTEN)["final"] == [0, 1, 2, 3]
    same_as_code(detections)


def test_x6_x7_one_detection_joins_three_events_and_a_later_merge_continues_the_oldest():
    # Three events 2.2 km apart. A GOES row (1250 m + 500 m on each side) touches the cells of each.
    three = [one(VIIRS, 0, 3 * H, -17.5), one(VIIRS, 1, 3 * H + 1, -17.48)]
    three += [one(VIIRS, 2, 3 * H + 2, -17.46), one(GOES, 600, 4 * H, -17.48)]
    found = replay(three, CODE)
    assert found["final"] == [0, 0, 0, 0]
    assert found["merges"] == [(T0 + 4 * H, 1, 0), (T0 + 4 * H, 2, 0)]
    assert found["events"][0] == ("abi+viirs", 2, 2)  # One VIIRS pass and one scan: HIGH.
    later = [*three, one(VIIRS, 3, 5 * H, -17.44), one(GOES, 1200, 6 * H, -17.45)]
    assert replay(later, CODE)["merges"][-1] == (T0 + 6 * H, 3, 0)
    same_as_code(later)


def test_x8_the_pass_count_of_the_code_changes_with_the_arrival_sequence():
    # Times 0, 20 and 40 minutes of one platform. In the code a time is a new pass if it is more
    # than 30 minutes from each kept time: 0, 20, 40 gives 2 passes, and 20, 0, 40 gives 1.
    first = [one(VIIRS, 0, 3 * H), one(VIIRS, 20 * M, 3 * H + 1), one(VIIRS, 40 * M, 3 * H + 2)]
    second = [one(VIIRS, 20 * M, 3 * H), one(VIIRS, 0, 3 * H + 1), one(VIIRS, 40 * M, 3 * H + 2)]
    assert replay(first, CODE)["events"][0] == ("viirs", 2, 1)  # MEDIUM
    assert replay(second, CODE)["events"][0] == ("viirs", 1, 0)  # LOW
    for detections in (first, second):
        assert replay(detections, WRITTEN)["events"][0] == ("viirs", 1, 0)  # One chain.
        same_as_code(detections)
    # As written, a level can go down: 0 and 40 minutes are two passes, then 20 joins them.
    down = replay(
        [one(VIIRS, 0, 3 * H), one(VIIRS, 40 * M, 4 * H), one(VIIRS, 20 * M, 5 * H)], WRITTEN
    )
    assert down["levels"] == [0, 1, 0] and down["counts"]["levels that go down"] == 1


def test_x9_goes_times_of_one_scan_are_one_pass():
    one_scan = [one(GOES, 7 * H + 1 * M, 8 * H), one(GOES, 7 * H + 9 * M, 8 * H + 1)]
    two_scans = [one(GOES, 7 * H + 9 * M, 8 * H), one(GOES, 7 * H + 11 * M, 8 * H + 1)]
    assert replay(one_scan, WRITTEN)["events"][0] == ("abi", 1, 0)
    assert replay(two_scans, WRITTEN)["events"][0] == ("abi", 2, 1)
    same_as_code(one_scan)
    same_as_code(two_scans)


def test_x10_a_high_event_that_merges_into_a_low_event_keeps_its_first_high_alert():
    detections = [
        one(VIIRS, 0, 3 * H, -17.5),  # Event 0: LOW.
        one(VIIRS, 60, 3 * H + 60, -17.46),  # Event 1: LOW, not a new level of event 0.
        one(GOES, 600, 4 * H, -17.46),  # Event 1: HIGH.
        one(("modis", "AQUA", "firms"), 120, 5 * H, -17.48, footprint=1000.0),  # Joins 0 and 1.
    ]
    found = replay(detections, CODE)
    assert [row[:3] for row in found["rises"]] == [(0, T0 + 3 * H, 0), (0, T0 + 4 * H, 2)]
    same_as_code(detections)


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5])
def test_the_reading_of_the_code_gives_the_fusion_of_the_code_on_random_detections(seed):
    pick = random.Random(seed)
    kinds = [VIIRS, ("viirs", "NOAA21", "inpe"), ("modis", "AQUA", "firms"), GOES]
    detections = []
    for _ in range(400):
        kind, seen = pick.choice(kinds), pick.randrange(0, 72 * H)
        lat, lon = PLACE[0] + pick.uniform(0, 0.05), PLACE[1] + pick.uniform(0, 0.05)
        late = pick.choice([10 * M, 3 * H, pick.randrange(0, 30 * H)])  # Late rows: out of order.
        detections.append(one(kind, seen, seen + late, lat, lon=lon, high=pick.random() < 0.1))
    detections.sort(key=lambda row: row[4])
    same_as_code(detections)
    assert replay(detections, WRITTEN)["final"]  # The written reading runs on the same rows.


def test_the_code_runs_in_one_process():
    # CLAUDE.md: one process. A thread pool stays in the process; a process pool does not. The
    # review of pull request 61 found a process pool in `trust/fusion_commands.py` (finding 8).
    for path in sorted(SRC.rglob("*.py")):
        used = {name for name in imports_of(path) if name.split(".")[0] == "multiprocessing"}
        used |= {name for name in imports_of(path) if name.endswith("ProcessPoolExecutor")}
        assert not used, (path.relative_to(SRC), sorted(used))
