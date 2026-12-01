"""Tests of the integrity rules of the check of the raw files, of the manifest and of safe reads.

Each test makes a small raw folder and its manifest in its own folder. No test reads `data/raw`.
"""

import hashlib
import json
import os
import stat

import pytest

from chispa import cli, config
from chispa.sources import raw_check, raw_files, raw_manifest
from tests.test_raw_files import DAY, T0, T1, T2, make_manifest, make_raw, write
from tests.test_raw_files import mask_arrays as masks
from tests.test_raw_files import mask_rows as rows
from tests.test_raw_files import npz_bytes as npz
from tests.test_raw_files import weather_arrays as measures
from tests.test_raw_files import wind_array as wind

FIRMS = "firms/VIIRS_SNPP_SP/2024-01-01_5d.csv"
POLLS = f"live/polls/{DAY}.csv"
MASK = f"live/goes_mask/2026/{DAY}.npz"


@pytest.fixture
def raw(tmp_path):
    root = make_raw(tmp_path / "raw")
    path, fingerprint = make_manifest(root, tmp_path / "trust")
    return root, path, fingerprint


def check(raw, bucket: bool = False) -> dict:
    found = raw_check.run(*raw, bucket)
    assert isinstance(found, dict), found
    return found


def at(found: dict, level: str) -> dict[str, str]:
    return {one["path"]: one["text"] for one in found["findings"] if one["level"] == level}


def test_the_same_files_pass_and_each_entry_of_the_manifest_is_accounted_for(raw):
    found = check(raw)
    assert found["code"] == 0 and found["areas"]["copy"] == "not done: add --copy and --scope"
    assert set(found["areas"].values()) - {found["areas"]["copy"]} == {
        "pass",
        "not done: add --bucket",
    }
    assert found["baseline"] == {"entries": 11, "accounted": {"ignored": 1, "same": 10}}
    assert found["not_in_manifest"] == {"operational": 2}
    assert "unanchored" in at(found, "info")["weather/2026/11.npz.part"]
    assert found["authenticity"].startswith("not checked")


def test_a_change_of_the_same_size_and_an_absent_file_fail(raw):
    path = raw[0] / FIRMS
    path.write_bytes(path.read_bytes().replace(b"3.1", b"9.1"))
    (raw[0] / MASK).unlink()
    found = check(raw)
    assert found["code"] == 4 and found["areas"]["integrity"] == "fail"
    assert at(found, "fail")[FIRMS].startswith("the SHA-256 is not that of the manifest")
    assert at(found, "fail")[MASK] == "the file of the manifest is absent"


def test_a_log_with_new_rows_keeps_its_start_and_a_cut_or_rewritten_log_fails(raw):
    path = raw[0] / POLLS
    start, row = path.read_bytes(), f"{T1},pass,end,ok,0\r\n".encode()
    path.write_bytes(start + row)
    found = check(raw)
    assert found["code"] == 0 and found["baseline"]["accounted"]["start kept"] == 1
    assert at(found, "info")[POLLS] == f"{len(row)} bytes after the anchored start: unanchored"
    path.write_bytes(start.replace(b",ok,", b",no,") + row)
    assert at(check(raw), "fail")[POLLS].startswith(f"the first {len(start)} bytes are not those")
    path.write_bytes(start[:-5])
    assert at(check(raw), "fail")[POLLS].startswith(f"the log has {len(start) - 5} bytes")


def test_new_rows_for_a_day_that_was_closed_need_a_person(tmp_path):
    root = make_raw(tmp_path / "raw")
    old = write(root, "live/polls/2026-11-20.csv", f"{','.join(raw_files.POLLS_HEADER)}\r\n")
    raw = (root, *make_manifest(root, tmp_path / "trust"))
    old.write_bytes(old.read_bytes() + f"{T0},pass,end,ok,0\r\n".encode())
    found = check(raw)
    assert found["code"] == 3
    assert (
        "no pass adds to a day before 2026-11-26"
        in at(found, "review")["live/polls/2026-11-20.csv"]
    )


def test_new_files_are_unanchored_and_unknown_or_temporary_files_need_a_person(raw):
    write(raw[0], "live/polls/2026-11-30.csv", f"{','.join(raw_files.POLLS_HEADER)}\r\n")
    assert at(check(raw), "info")["live/polls/2026-11-30.csv"].endswith("unanchored")
    write(raw[0], "newsource/x.csv", "a\n")
    write(raw[0], "osm/roads.part", "{")
    write(raw[0], "river/2027.xml", "<a/>")
    found = check(raw)
    assert found["code"] == 3
    assert set(at(found, "review")) == {"newsource/x.csv", "osm/roads.part", "river/2027.xml"}
    assert found["not_in_manifest"]["unknown"] == 1


def test_the_weather_of_the_month_in_progress_changes_with_no_failure(raw):
    write(raw[0], "weather/2026/11.npz.part", npz(**measures(4)))
    write(raw[0], "wind/2026/11.npz.part", npz(wind=wind(4)))
    assert check(raw)["code"] == 0
    part = raw[0] / "weather/2026/11.npz.part"
    part.write_bytes(part.read_bytes()[:100])
    assert check(raw)["areas"]["structure"] == "fail"
    write(raw[0], "weather/2026/11.npz.part", npz(**measures(4)))
    write(raw[0], "weather/2026/11.npz", npz(**measures(30)))
    found = check(raw)
    assert (
        found["code"] == 3
        and "its complete month exists" in at(found, "review")["weather/2026/11.npz.part"]
    )


def test_a_changed_mask_file_cannot_pass_with_schema_1(raw):
    write(raw[0], MASK, npz(**masks([T0, T1, T2])))
    log = raw[0] / f"live/goes_mask/{DAY}.csv"
    log.write_bytes(log.read_bytes() + rows([T2]).encode())
    found = check(raw)
    assert found["code"] == 3 and found["baseline"]["accounted"]["not provable"] == 1
    assert "A same scan count is not proof" in at(found, "review")[MASK]


def test_schema_2_shows_that_the_old_scans_of_a_mask_file_stay(tmp_path):
    root = make_raw(tmp_path / "raw")
    parent, _ = make_manifest(root, tmp_path / "trust")
    digests = raw_files.scan_digests((root / MASK).open("rb"))
    body = json.loads(parent.read_text())
    for entry in body["files"]:
        entry |= {"scans": digests} if entry["path"] == MASK else {}
    more = {"schema_version": 2, "files": body["files"], "approved_changes": []}
    more["parent_sha256"] = hashlib.sha256(parent.read_bytes()).hexdigest()
    raw = (root, *make_manifest(root, tmp_path / "trust", **more))
    write(root, MASK, npz(**masks([T0, T1, T2])))
    log = root / f"live/goes_mask/{DAY}.csv"
    log.write_bytes(log.read_bytes() + rows([T2]).encode())
    found = check(raw)
    assert (
        found["code"] == 0
        and at(found, "info")[MASK] == "1 scans after the anchored scans: unanchored"
    )
    changed = masks([T0, T1, T2])
    changed["mask"][0, 1, 1] = 30
    write(root, MASK, npz(**changed))
    assert at(check(raw), "fail")[MASK] == "an anchored scan changed, moved or is absent"


def test_a_symlink_and_a_special_file_fail_and_the_check_does_not_open_them(
    raw, tmp_path, monkeypatch
):
    outside = write(tmp_path, "outside.csv", "latitude,longitude\n1,2")
    os.symlink(outside, raw[0] / "firms/VIIRS_SNPP_SP/2024-01-06_5d.csv")
    os.mkfifo(raw[0] / "live/polls/pipe")
    opened, real = [], os.open
    monkeypatch.setattr(
        raw_manifest.os,
        "open",
        lambda path, *a, **k: opened.append(str(path)) or real(path, *a, **k),
    )
    found = check(raw)
    assert found["code"] == 4
    failed = at(found, "fail")
    assert set(failed) == {"firms/VIIRS_SNPP_SP/2024-01-06_5d.csv", "live/polls/pipe"}
    assert failed["live/polls/pipe"].startswith("the entry is a special file")
    assert not [path for path in opened if path.endswith(("2024-01-06_5d.csv", "pipe"))]


def test_a_hard_link_needs_a_person(raw):
    os.link(raw[0] / FIRMS, raw[0].parent / "second-name.csv")
    assert at(check(raw), "review")[FIRMS].startswith("the file has 2 names")


def test_the_check_cannot_run_with_a_root_that_is_a_symlink_or_a_wrong_fingerprint(raw, tmp_path):
    os.symlink(raw[0], tmp_path / "link")
    assert raw_check.run(tmp_path / "link", raw[1], raw[2], False).startswith(
        "The check cannot run."
    )
    assert "Do not use this manifest" in raw_check.run(raw[0], raw[1], "0" * 64, False)
    found = raw_check.run(raw[0], raw[1], None, False)
    assert found["code"] == 3 and "--sha256" in at(found, "review")[""]


@pytest.mark.parametrize(
    "change",
    [
        {"path": "../x"},
        {"path": "/abs/x"},
        {"path": "a\\b"},
        {"path": "a/./b"},
        {"path": ".DS_STORE"},  # The name of the first entry, with other letter case.
        {"sha256": "ABC"},
        {"bytes": True},
        {"scans": ["no"]},
    ],
)
def test_a_manifest_with_a_bad_entry_cannot_be_used(raw, change):
    body = json.loads(raw[1].read_text())
    body["files"][1] |= change
    raw[1].write_text(json.dumps(body))
    assert raw_check.run(raw[0], raw[1], None, False).startswith("The check cannot run.")


@pytest.mark.parametrize(
    "change",
    [
        {"file_count": 1},
        {"total_bytes": 1},
        {"schema_version": 3},
        {"algorithm": "md5"},
        {"key": 1},
    ],
)
def test_a_manifest_with_bad_totals_or_keys_cannot_be_used(raw, change):
    raw[1].write_text(json.dumps(json.loads(raw[1].read_text()) | change))
    assert raw_check.run(raw[0], raw[1], None, False).startswith("The check cannot run.")


def test_the_check_changes_no_file_and_runs_on_a_folder_that_cannot_be_written(raw):
    def state() -> dict:
        return {
            path: (
                path.stat().st_size,
                path.stat().st_mtime_ns,
                hashlib.sha256(path.read_bytes()).digest(),
            )
            for path in sorted(raw[0].rglob("*"))
            if path.is_file()
        }

    before = state()
    first = raw_check.to_json(check(raw))
    paths = [raw[0], *raw[0].rglob("*")]
    for path in paths:
        path.chmod(path.stat().st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    try:
        assert raw_check.to_json(check(raw)) == first  # The same files give the same report.
    finally:
        for path in paths:
            path.chmod(path.stat().st_mode | stat.S_IWUSR)
    assert state() == before


def test_a_file_that_changes_during_the_check_needs_a_person(raw, monkeypatch):
    walk = raw_manifest.walk

    def walk_then_change(root):
        tree = walk(root)
        path = root / FIRMS
        path.write_bytes(path.read_bytes() + b"\n")
        return tree

    monkeypatch.setattr(raw_manifest, "walk", walk_then_change)
    found = check(raw)
    assert found["code"] == 3 and found["baseline"]["accounted"]["not read"] == 1
    assert at(found, "review")[FIRMS].startswith(
        "the file changed or was replaced during the check"
    )


def test_the_command_gives_the_report_and_its_exit_code(tmp_path, capsys):
    # The raw folder of the command must be that of the test (`conftest.py`), before a write.
    if not config.RAW_DIR.resolve().is_relative_to(tmp_path.resolve()):
        raise RuntimeError(f"config.RAW_DIR is {config.RAW_DIR}: not in the folder of the test.")
    make_raw(config.RAW_DIR)
    path, fingerprint = make_manifest(config.RAW_DIR, tmp_path / "trust")
    with pytest.raises(SystemExit) as stop:
        cli.main(["verify", "--manifest", str(path), "--sha256", fingerprint, "--json"])
    assert stop.value.code == 0 and json.loads(capsys.readouterr().out)["code"] == 0
    with pytest.raises(SystemExit) as stop:
        cli.main(["verify", "--manifest", str(path), "--sha256", "0" * 64])
    assert "Do not use this manifest" in str(stop.value.code)
