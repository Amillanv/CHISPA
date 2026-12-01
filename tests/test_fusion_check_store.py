"""Tests of `chispa fusion-check` on stores and raw folders: the second grouping of the fires, the
replay at a time, the times of the live rows and of the GOES view, and the command.

Each test makes its store and its raw files in its own folder with the code of CHISPA, and the
check must agree with them. A change of the store or of the fire grid, as a defect would make it,
must be found. No test reads `data/`.
"""

import json
import sqlite3

import numpy as np
import pytest

from chispa import cli, config, engine
from chispa.fusion import fires as code_fires
from chispa.fusion.issued import Replay
from chispa.fusion.store import add_detections, open_store
from chispa.grid import Grid
from chispa.sources import scars as code_scars
from chispa.trust import (
    fusion_events,
    fusion_fires,
    fusion_replay,
    fusion_times,
)
from chispa.trust.independent import fire_groups, fires
from chispa.trust.independent.events import CODE
from chispa.trust.raw_scope import EXACT, UNEXPLAINED
from chispa.trust.store_tables import EVENT_FIELDS, connect
from chispa.trust.store_tally import same_groups
from tests.test_fusion_check import VIIRS, H, one, replay
from tests.test_raw_files import npz_bytes, write
from tests.test_store_check import DETECTIONS
from tests.test_store_check import make_store as make_fused
from tests.test_store_sources import DAY, LIVE_GOES, make_fires, make_raw
from tests.test_store_sources import make_store as make_built

U = fire_groups.UNDEFINED
EVENT_COLUMNS = ("id", *EVENT_FIELDS)


def test_x11_to_x13_cells_join_at_a_corner_in_the_margin_and_not_across_the_grid_edge():
    # Width 5: (0, 0) and (1, 1) touch at a corner; (0, 4) and (1, 0) have the numbers 4 and 5.
    fire, first = fire_groups.dated_fires(
        np.array([0, 6, 4, 5]), np.array([100, 103, 150, 150]), 5, 7
    )
    assert fire[0] == fire[1] and fire[2] != fire[3] and first.tolist() == [100, 103, 150, 150]
    seven, _ = fire_groups.dated_fires(np.array([0, 1]), np.array([100, 107]), 5, 7)
    eight, _ = fire_groups.dated_fires(np.array([0, 1]), np.array([100, 108]), 5, 7)
    assert seven[0] == seven[1] and eight[0] != eight[1]


def test_x14_a_tie_has_no_fire_as_written_and_the_larger_first_cell_in_the_code():
    # Scar 7: 2 dated pixels of fire 3, 2 of fire 8, 3 pixels with no day. Scar 9: no dated pixel.
    fire = np.array([3, 3, 8, 8, U, U, U, U, U])
    scar = np.array([7, 7, 7, 7, 7, 7, 7, 9, 9])
    code, ties = fire_groups.fill(fire, scar, "code")
    written, _ = fire_groups.fill(fire, scar, "written")
    assert code.tolist() == [3, 3, 8, 8, 8, 8, 8, 9, 9]
    assert written.tolist() == [3, 3, 8, 8, U, U, U, 9, 9]
    assert ties == {"scars with a tie": 1, "pixels of a tie": 3}
    # A tie in a scar with each pixel dated gives no pixel to a fire: it is not counted.
    _, ties = fire_groups.fill(np.array([3, 8]), np.array([7, 7]), "written")
    assert ties == {"scars with a tie": 0, "pixels of a tie": 0}


def test_a_scar_joins_pixels_of_one_month_at_a_corner_with_8_links_only():
    months = np.array([[1, 1, 0, 0], [0, 0, 1, 0], [2, 2, 0, 0]], np.uint8)
    rows, cols = np.nonzero(months)
    eight = fire_groups.scars(rows, cols, months[rows, cols], 8)
    four = fire_groups.scars(rows, cols, months[rows, cols], 4)
    assert len(set(eight.tolist())) == 2 and len(set(four.tolist())) == 3


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5, 6])
def test_the_second_grouping_gives_the_scars_and_the_fires_of_the_code(seed):
    generator = np.random.default_rng(seed)
    fine, coarse = Grid(-57.0, -17.0, 0.001, 48, 40), Grid(-57.0, -17.0, 0.004, 12, 10)
    months = np.zeros((40, 48), np.uint8)
    for _ in range(30):
        row, col = generator.integers(0, 36), generator.integers(0, 44)
        high, wide = generator.integers(1, 7, 2)
        months[row : row + high, col : col + wide] = generator.choice([1, 6, 7, 8, 9])
    days = np.zeros((12, 10, 12), np.uint16)  # January has no month before it.
    days[0] = generator.choice([0, 5, 20], (10, 12))
    days[5:9] = generator.choice([0, 0, 170, 175, 182, 190, 230], (4, 10, 12))
    numbers_of_scars = code_scars.find_scars(months)
    _, numbers = code_fires.find_fires(months, numbers_of_scars, fine, days, coarse)
    rows, cols = np.nonzero(numbers)
    month = months[rows, cols].astype(np.int64)
    lats, lons = fires.centres(rows, cols, (fine.west, fine.north, fine.pixel_deg, 48, 40))
    grid = (coarse.west, coarse.north, coarse.pixel_deg, coarse.width, coarse.height)
    day = fires.pixel_days(lats, lons, month, days, (grid, config.EVAL_MONTHS_BEFORE))
    cell_row, cell_col, _ = fires.burn_cells(lats, lons, grid)
    scar = fire_groups.scars(rows, cols, month, config.SCAR_CONNECTIVITY)
    assert same_groups(numbers_of_scars[rows, cols], scar).all()
    dated, _ = fire_groups.dated_fires(cell_row * 12 + cell_col, day, 12, config.EVAL_DAY_MARGIN)
    labels, _ = fire_groups.fill(dated, scar, "code")
    assert same_groups(numbers[rows, cols], labels).all()


def test_a_fire_of_january_has_no_month_before_it(tmp_path, monkeypatch):
    # The map month is uint8: without a signed month, January minus one month is 255.
    path, raw, _ = make_fires(tmp_path, monkeypatch)
    with np.load(raw / "scars/2024/r00000_c00000.npz") as tile:
        months = tile["month"]
    months[months == 8] = 1
    write(raw, "scars/2024/r00000_c00000.npz", npz_bytes(month=months))
    found = fusion_fires.run({"store": str(path), "raw": str(raw), "year": 2024})
    assert found["code"]["pixels in a fire with other pixels"] == 0


def test_a_year_with_no_dated_pixel_gives_one_fire_to_each_scar():
    # Review of PR 61, finding 5: with no dated pixel, the scars have no owner.
    labels, ties = fire_groups.fill(np.array([U, U, U]), np.array([4, 4, 5]), "code")
    assert labels[0] == labels[1] != labels[2] and ties == {
        "scars with a tie": 0,
        "pixels of a tie": 0,
    }


def test_the_sample_reports_the_times_that_no_unit_compares(tmp_path):
    # Review of PR 61, finding 1: the second before the first year has no unit.
    found = fusion_replay.samples(connect(make_fused(tmp_path / "in_use")), [2024], [])
    start = fusion_replay.seconds("2024-01-01T00:00:00+00:00")
    assert found["selected times outside each unit"] == [start - 1]
    assert found["distinct times compared"] == found["distinct times selected"] - 1


def test_an_empty_store_is_not_checked_and_does_not_fail(tmp_path, capsys):
    # Review of PR 61, finding 6: no detection, no unit.
    path = tmp_path / "store" / "chispa.sqlite"
    path.parent.mkdir()
    open_store(path).close()
    (tmp_path / "raw").mkdir()
    with pytest.raises(SystemExit) as stop:
        cli.main(["fusion-check", str(path), "--raw", str(tmp_path / "raw")])
    assert (
        stop.value.code == 3
        and "NOT CHECKED: the store has no detection" in capsys.readouterr().out
    )


def current(path, times: dict) -> dict:
    task = {"store": str(path), "years": [2024], "variant": "current"}
    return fusion_events.run(task | {"times": times, "follow": {}})


def test_the_state_at_each_time_is_the_state_of_the_replay_code(tmp_path):
    unit = fusion_events.load(connect(make_fused(tmp_path / "in_use")), [2024], "id")
    side = fusion_replay._prepare(unit["issued"], unit["merges"], unit["levels"])
    for count, time in enumerate(unit["available"], start=1):
        groups, _ = fusion_replay._state(side, count, time)
        code = Replay([(float(at), one, two) for at, one, two in unit["merges"]])
        code.advance(float(time))
        roots = np.array([code.root(issued) for issued in unit["issued"][:count]])
        assert same_groups(groups, roots).all()


def test_the_replay_agrees_and_a_merge_time_one_second_late_is_found(tmp_path):
    path = make_fused(tmp_path / "in_use")
    (at,) = connect(path).execute("SELECT at FROM merges").fetchone()
    times = {"merge": fusion_replay._around([fusion_replay.seconds(at)])}
    found = current(path, times)
    assert found["outcome"] == EXACT and found["replay"]["merge"]["times with a difference"] == 0
    with sqlite3.connect(path) as store:
        store.execute("UPDATE merges SET at = replace(at, ':00+00:00', ':01+00:00')")
    found = current(path, times)
    assert found["outcome"] == UNEXPLAINED and "merge: only in the store" in found["counts"]
    assert found["replay"]["merge"]["times with a difference"] == 1


def test_an_event_row_with_no_member_is_a_difference(tmp_path):
    # Review of PR 61, finding 3: the check read only the events of the second fusion.
    path = make_fused(tmp_path / "in_use")
    with sqlite3.connect(path) as store:
        store.execute("INSERT INTO events SELECT 20249999999, " + ", ".join(EVENT_COLUMNS[1:])
                      + " FROM events LIMIT 1")  # fmt: skip
    found = current(path, {})
    assert found["outcome"] == UNEXPLAINED
    assert found["counts"]["event: no event of the second fusion has its members"] == 1
    assert found["effect"]["events of the store with no event of the same members"] == 1


def test_a_changed_level_of_a_membership_is_a_difference(tmp_path):
    path = make_fused(tmp_path / "in_use")
    with sqlite3.connect(path) as store:
        store.execute("UPDATE memberships SET level = 'HIGH' WHERE level = 'LOW'")
    found = current(path, {})
    assert found["outcome"] == UNEXPLAINED and "the level after a detection" in found["counts"]


def test_a_rise_of_a_joined_event_counts_also_if_the_final_event_had_the_level_before():
    # Review of PR 61, finding 4. Event 0 starts MEDIUM (a high confidence). Event 1 starts LOW,
    # rises to MEDIUM with a second pass, then merges into event 0, which had MEDIUM before.
    modis = ("modis", "AQUA", "firms")
    detections = [one(VIIRS, 0, 3 * H, -17.5, high=True), one(VIIRS, 60, 3 * H + 1, -17.46)]
    detections += [
        one(VIIRS, 2400, 3 * H + 2, -17.46),
        one(modis, 3000, 4 * H, -17.48, footprint=1000.0),
    ]
    found = replay(detections, CODE)
    assert [row[5] for row in found["rises"]] == [
        0,
        3,
    ]  # The rise of detection 2 is not at the end.
    unit = {"ids": [10, 11, 12, 13], "keys": [("firms", "x", str(n), 0, 0) for n in range(4)]}
    report = fusion_events.followed(unit, found, {"all": [10, 11, 12, 13]})["all"]
    assert report["started an event"] == 2 and report["raised the level of an existing event"] == 2
    assert report["examples"][2]["raised its event to"] == "MEDIUM"


def test_a_live_row_seen_before_its_publication_is_followed(tmp_path):
    raw = make_raw(tmp_path / "raw")
    write(raw, f"live/goes/{DAY}.csv", LIVE_GOES.replace("T14:41:00", "T14:40:10"))
    store = connect(make_built(raw, tmp_path / "store" / "chispa.sqlite"))
    found = fusion_times.followed(store, raw)
    assert len(found["ids"][fusion_times.EARLY]) == 1
    assert found["times before the publication"] == [fusion_replay.seconds(f"{DAY}T14:40:10+00:00")]
    assert len(found["ids"]["a live row with an estimate"]) == 1  # The INPE row read 28 min late.


def test_the_goes_view_time_of_a_file_with_no_noaa_time_and_a_scan_with_no_mask(tmp_path):
    first, second = "2026-11-22T10:00:00+00:00", "2026-11-22T10:10:00+00:00"
    arrays = {"times": np.array([first]), "seen": np.array(["2026-11-22T10:40:00+00:00"])}
    write(tmp_path, "live/goes_mask/2026/2026-11-22.npz", npz_bytes(**arrays))
    header = "observed_at,first_seen_at,published_at\r\n"
    rows = f"{first},2026-11-22T10:40:00+00:00,2026-11-22T10:10:30+00:00\r\n"
    rows += f"{second},2026-11-22T10:40:00+00:00,2026-11-22T10:20:05+00:00\r\n"
    write(tmp_path, "live/goes_mask/2026-11-22.csv", header + rows)
    write(tmp_path, "goes_mask/2026/2026-11-22.npz", npz_bytes(times=np.array([second])))
    found = fusion_times.goes_view(tmp_path)
    # The view: a late read (40 > 15 minutes) gets 10:10 + 3 minutes; with the NOAA time 10:13:30.
    moved = found["scans available earlier than with the NOAA time (seconds)"]
    assert moved == {"scans": 1, "least": 30, "most": 30, "sum": 30}
    before = found["scans available before the NOAA publication (seconds before)"]
    assert before["recorded first view"] == {"scans": 0, "by 1 second": 0}
    no_look = found["logged scans with no live mask"]
    assert no_look == {"scans": 1, "with a recorded mask of the hour": 1, "with no look": 0}


def test_a_scan_later_than_with_the_noaa_time_is_not_counted_as_earlier(tmp_path):
    # Review of PR 61, finding 7. The file time 10:30:30 is 20 s after the NOAA time 10:30:10.
    scan, seen = "2026-11-23T10:20:00+00:00", "2026-11-23T11:00:00+00:00"
    arrays = {"times": np.array([scan]), "seen": np.array([seen])}
    arrays["published"] = np.array(["2026-11-23T10:30:30+00:00"])
    write(tmp_path, "live/goes_mask/2026/2026-11-23.npz", npz_bytes(**arrays))
    log = f"observed_at,first_seen_at,published_at\r\n{scan},{seen},2026-11-23T10:30:10+00:00\r\n"
    write(tmp_path, "live/goes_mask/2026-11-23.csv", log)
    found = fusion_times.goes_view(tmp_path)
    assert found["scans available earlier than with the NOAA time (seconds)"] == {"scans": 0}
    later = found["scans available later than with the NOAA time (seconds)"]
    assert later == {"scans": 1, "least": 20, "most": 20, "sum": 20}
    no_look = found["logged scans with no live mask"]  # Review of PR 61, finding 9.
    assert no_look == {"scans": 0, "with a recorded mask of the hour": 0, "with no look": 0}


def test_the_command_passes_on_a_sound_store_and_fails_on_a_changed_fire(
    tmp_path, monkeypatch, capsys
):
    path, raw, numbers = make_fires(tmp_path, monkeypatch)
    store = open_store(path)
    add_detections(store, DETECTIONS)
    engine.fuse_year(store, 2024)
    store.close()
    with pytest.raises(SystemExit) as stop:  # The path that ships: each task in this process.
        cli.main(["fusion-check", str(path), "--raw", str(raw), "--json"])
    report = json.loads(capsys.readouterr().out)
    assert stop.value.code == 0, report["findings"]
    with sqlite3.connect(path) as changed:  # Review of PR 61, finding 3: an event with no member.
        changed.execute("INSERT INTO events SELECT 20249999999, " + ", ".join(EVENT_COLUMNS[1:])
                        + " FROM events LIMIT 1")  # fmt: skip
    with pytest.raises(SystemExit) as stop:
        cli.main(["fusion-check", str(path), "--raw", str(raw)])
    out = capsys.readouterr().out
    assert stop.value.code == 4 and "no event of the second fusion has its members" in out
    with sqlite3.connect(path) as changed:
        changed.execute("DELETE FROM events WHERE id = 20249999999")
    with pytest.raises(SystemExit) as stop:
        cli.main(["fusion-check", str(path), "--raw", str(raw), "--json"])
    report = json.loads(capsys.readouterr().out)
    assert stop.value.code == 0, report["findings"]
    assert report["events"]["current"]["units"]["2024"]["outcome"] == EXACT
    assert report["fires"]["2024"]["code"]["pixels in a fire with other pixels"] == 0
    rows, cols = np.nonzero(numbers)
    numbers[rows[0], cols[0]] = numbers.max() + 1  # One pixel of a fire becomes a new fire.
    write(tmp_path, "store/fires/2024.npz", npz_bytes(numbers=numbers))
    with pytest.raises(SystemExit) as stop:
        cli.main(["fusion-check", str(path), "--raw", str(raw)])
    assert stop.value.code == 4 and "pixels in a fire with other pixels" in capsys.readouterr().out
