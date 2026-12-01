"""Tests of the manifest of schema 2: the candidate, the roles, and the kinds of a change.

Each test makes a small raw folder, a parent manifest of schema 1 and a candidate in its own
folder. No test reads `data/raw`.
"""

import hashlib
import json

import pytest

from chispa import cli, config
from chispa.sources import raw_candidate, raw_check, raw_commands
from chispa.sources.raw_manifest import ManifestError
from tests.test_raw_check import FIRMS, MASK, POLLS, at
from tests.test_raw_files import DAY, T0, T1, T2, make_manifest, make_raw, write
from tests.test_raw_files import mask_arrays as masks
from tests.test_raw_files import mask_rows as rows
from tests.test_raw_files import npz_bytes as npz

MADE = {"created_at": "2026-12-01T00:00:00+00:00", "repository": "r"}
LOG = f"live/goes_mask/{DAY}.csv"
GAP = {"path": MASK, "kind": "no mask", "detail": "d", "cause": "c", "evidence": "e", "impact": "i"}


def candidate(tmp_path, root, evidence: dict | None = None) -> tuple:
    """Write a parent of schema 1 and a candidate beside it. Return the candidate, its SHA-256 and
    the parent."""
    parent, fingerprint = make_manifest(root, tmp_path / "trust")
    body = raw_candidate.build(root, parent, fingerprint, evidence or {}, MADE)
    path = tmp_path / "trust" / "candidate.json"
    path.write_text(json.dumps(body))
    return path, hashlib.sha256(path.read_bytes()).hexdigest(), parent


def check_with(root, path, fingerprint) -> dict:
    found = raw_check.run(root, path, fingerprint, False)
    assert isinstance(found, dict), found
    return found


def entries(path) -> dict:
    return {entry["path"]: entry for entry in json.loads(path.read_text())["files"]}


def test_a_candidate_keeps_its_parent_and_the_roles_and_approves_nothing(tmp_path):
    root = make_raw(tmp_path / "raw")
    path, fingerprint, parent = candidate(tmp_path, root)
    before, body = parent.read_bytes(), json.loads(path.read_text())
    assert body["parent_sha256"] == hashlib.sha256(before).hexdigest()
    assert body["approved_changes"] == [] and body["schema_version"] == 2
    files = entries(path)
    assert files[FIRMS] | {"role": "immutable", "since": "parent"} == files[FIRMS]
    assert files[POLLS]["role"] == "operational" and files[POLLS]["rows"] == 1
    assert files[LOG]["role"] == "append-only" and files[LOG]["parent_bytes"] == files[LOG]["bytes"]
    assert files[MASK]["since"] == "parent" and [s["time"] for s in files[MASK]["scans"]] == [
        T0,
        T1,
    ]
    assert files["weather/2026/11.npz.part"]["role"] == "mutable"
    assert body["not_anchored"] == [".DS_Store: no data"]
    assert check_with(root, path, fingerprint)["code"] == 0
    assert parent.read_bytes() == before  # The parent of schema 1 does not change.


def test_new_content_starts_with_the_candidate_and_a_failure_stops_it(tmp_path):
    root = make_raw(tmp_path / "raw")
    parent, fingerprint = make_manifest(root, tmp_path / "trust")
    write(root, "live/polls/2026-11-30.csv", "polled_at,source,item,result,new_rows\r\n")
    write(root, MASK, npz(**masks([T0, T1, T2])))
    (root / LOG).write_bytes((root / LOG).read_bytes() + rows([T2]).encode())
    body = raw_candidate.build(root, parent, fingerprint, {}, MADE)
    files = {entry["path"]: entry for entry in body["files"]}
    assert files["live/polls/2026-11-30.csv"]["since"] == "candidate"
    assert files[MASK]["since"] == "candidate" and files[MASK]["parent_scans"] is None
    (root / FIRMS).write_bytes((root / FIRMS).read_bytes().replace(b"3.1", b"9.1"))
    with pytest.raises(ManifestError, match="The check has 1 failures"):
        raw_candidate.build(root, parent, fingerprint, {}, MADE)


@pytest.mark.parametrize(
    "lines, kind",
    [
        (lambda head, a, b: head + b + a, "reordered"),
        (lambda head, a, b: head + a + a + b, "duplicated"),
        (lambda head, a, b: head + a.replace(b",10,", b",11,") + b, "missing_or_modified"),
    ],
)
def test_a_change_of_anchored_rows_has_its_kind(tmp_path, lines, kind):
    root = make_raw(tmp_path / "raw")
    path, fingerprint, _ = candidate(tmp_path, root)
    head, first, second = (root / LOG).read_bytes().splitlines(keepends=True)
    (root / LOG).write_bytes(lines(head, first, second))
    found = check_with(root, path, fingerprint)
    assert found["code"] == 4 and f'"{kind}"' in at(found, "fail")[LOG]


@pytest.mark.parametrize(
    "times, kind, level",
    [
        ([T1], '"missing"', "fail"),
        ([T1, T0], '"reordered"', "fail"),
        ([T0, T0, T1], '"duplicated"', "fail"),
        ([T0, T1, T1], "(duplicated)", "review"),  # The anchored scans stay; a repeat comes after.
    ],
)
def test_a_change_of_anchored_scans_has_its_kind(tmp_path, times, kind, level):
    root = make_raw(tmp_path / "raw")
    path, fingerprint, _ = candidate(tmp_path, root)
    write(root, MASK, npz(**masks(times)))
    found = check_with(root, path, fingerprint)
    assert found["code"] == {"fail": 4, "review": 3}[level] and kind in at(found, level)[MASK]


def test_an_anchored_row_again_after_the_anchored_rows_is_for_a_person(tmp_path):
    root = make_raw(tmp_path / "raw")
    path, fingerprint, _ = candidate(tmp_path, root)
    (root / LOG).write_bytes((root / LOG).read_bytes() + rows([T1]).encode())
    found = check_with(root, path, fingerprint)
    assert "(duplicated)" in [x["text"] for x in found["findings"] if x["path"] == LOG][-1]


def test_a_changed_pixel_is_a_modified_scan_and_new_scans_are_unanchored(tmp_path):
    root = make_raw(tmp_path / "raw")
    path, fingerprint, _ = candidate(tmp_path, root)
    changed = masks([T0, T1])
    changed["mask"][0, 3, 4] = 30
    write(root, MASK, npz(**changed))
    assert '"modified": ["' + T0 in at(check_with(root, path, fingerprint), "fail")[MASK]
    write(root, MASK, npz(**masks([T0, T1, T2])))
    (root / LOG).write_bytes((root / LOG).read_bytes() + rows([T2]).encode())
    found = check_with(root, path, fingerprint)
    assert found["code"] == 0 and at(found, "info")[MASK].startswith("1 scans after the anchored")


def test_a_role_that_is_not_the_role_of_the_family_fails(tmp_path):
    root = make_raw(tmp_path / "raw")
    path, _, _ = candidate(tmp_path, root)
    body = json.loads(path.read_text())
    for entry in body["files"]:
        entry["role"] = "append-only" if entry["path"] == POLLS else entry["role"]
    path.write_text(json.dumps(body))
    found = check_with(root, path, None)
    assert "has the role append-only" in at(found, "fail")[POLLS]


@pytest.mark.parametrize(
    "change",
    [
        lambda entry: entry | {"role": "fixed"},
        lambda entry: entry | {"since": "always"},
        lambda entry: entry | {"rows": 9} if "rows" in entry else entry | {"role": "x"},
        lambda entry: (
            entry | {"scans": [{"time": T0}]} if "scans" in entry else entry | {"since": 1}
        ),
    ],
)
def test_a_schema_2_entry_in_a_bad_form_cannot_be_used(tmp_path, change):
    root = make_raw(tmp_path / "raw")
    path, _, _ = candidate(tmp_path, root)
    body = json.loads(path.read_text())
    body["files"] = [change(e) if e["path"] in (MASK, POLLS) else e for e in body["files"]]
    path.write_text(json.dumps(body))
    assert raw_check.run(root, path, None, False).startswith("The check cannot run.")


def test_an_unresolved_difference_is_a_note_and_not_an_approval(tmp_path):
    root = make_raw(tmp_path / "raw")
    path, fingerprint, _ = candidate(tmp_path, root, {"unresolved": [GAP]})
    assert json.loads(path.read_text())["approved_changes"] == []
    found = check_with(root, path, fingerprint)
    assert at(found, "info")[MASK].startswith("unresolved historical difference (no mask)")
    body = json.loads(path.read_text()) | {"unresolved": [GAP | {"extra": 1}]}
    path.write_text(json.dumps(body))
    assert raw_check.run(root, path, None, False).startswith("The check cannot run.")


def test_the_manifest_command_writes_one_new_file_outside_the_repository(tmp_path, capsys):
    if not config.RAW_DIR.resolve().is_relative_to(tmp_path.resolve()):
        raise RuntimeError(f"config.RAW_DIR is {config.RAW_DIR}: not in the folder of the test.")
    parent, fingerprint = make_manifest(make_raw(config.RAW_DIR), tmp_path / "trust")
    out = tmp_path / "candidate.json"
    cli.main(["manifest", "--parent", str(parent), "--sha256", fingerprint, "--out", str(out)])
    assert "It is not installed and not approved." in capsys.readouterr().out
    assert json.loads(out.read_text())["parent_sha256"] == fingerprint
    for place in (out, raw_commands.REPOSITORY / "candidate.json"):
        with pytest.raises(SystemExit, match="give a new file outside"):
            cli.main(
                ["manifest", "--parent", str(parent), "--sha256", fingerprint, "--out", str(place)]
            )
