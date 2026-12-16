"""Tests of the command `chispa verify`: the stages, the statuses, the findings and the exit code.

The raw stage runs on a small raw folder. The checks of the store, the fusion and the models have
their own tests: here a small report stands in for each of them, thus no test needs a store. Each
test makes its folders in its own folder.
"""

import json
from pathlib import Path

import pytest

from chispa import cli, config
from chispa.evaluation import evidence
from chispa.evaluation.checks import severity_evidence
from chispa.evaluation.forecast import forecast_evidence
from chispa.trust import fusion_commands, seal, store_commands
from chispa.trust.model_check import model_commands
from tests.test_raw_files import make_manifest, make_raw, write

OLD = {"area": "database", "path": "detections", "level": "fail", "text": "12 rows break a rule"}
NEW = {"area": "sources", "path": "firms", "level": "review", "text": "1 row has no detection"}
NOTE = {"area": "sources", "path": "inpe", "level": "info", "text": "70 repeated rows"}


def approve(monkeypatch) -> None:
    """The owner approved the reference of a test. `test_seal.py` has the tests of the seal."""
    found = {"verdict": seal.PASS, "lines": ["PASS seal 1 SHA256:test"], "more_lines": 0}
    found |= {"key": "SHA256:test", "seal_at_least": 1, "program": "zerotrust", "status": 0}
    monkeypatch.setattr(seal, "examine", lambda folder, anchor: found)


@pytest.fixture(autouse=True)
def approved(monkeypatch) -> None:
    approve(monkeypatch)


def stand_in(findings: list[dict], code: int) -> dict:
    """A report of one stage, with only what `verify` reads."""
    return {"findings": findings, "code": code, "result": "x"}


def verify(capsys, *arguments) -> tuple[int, dict]:
    """Run the command, and return its exit code and its report."""
    with pytest.raises(SystemExit) as stop:
        cli.main(["verify", "--json", *map(str, arguments)])
    return stop.value.code, json.loads(capsys.readouterr().out)


def make_release(tmp_path) -> Path:
    """Release 1 of a reference folder, with the approved files of the raw stage."""
    folder = tmp_path / "reference" / "releases" / "1"
    manifest, _ = make_manifest(make_raw(config.RAW_DIR), tmp_path / "made")
    write(folder, "raw/manifest.json", manifest.read_bytes())
    write(folder, "raw/known-findings.json", json.dumps({"known": []}))
    return folder


@pytest.fixture
def release(tmp_path) -> Path:
    return make_release(tmp_path)


def test_quick_mode_does_the_raw_check_and_names_each_check_that_it_omits(release, capsys):
    reference = release.parent.parent
    code, found = verify(capsys, "--quick", "--reference", reference)
    assert (code, found["mode"], found["reference"]["release"]) == (0, "quick", 1)
    assert found["reference"]["seal"]["verdict"] == "PASS" and found["result"].startswith("PASS")
    assert found["checks"]["raw"]["status"] == "ran" and found["checks"]["raw"]["code"] == 0
    # Not in the quick mode: the bucket, the store, the fusion and the 4 runs of the models.
    assert len(found["statuses"]["not in this mode"]) == 7
    assert found["findings"] == {"found": 0, "absent": 0, "new": 0}
    # A temporary file is a finding that the release does not know: a new finding.
    write(config.RAW_DIR, "firms/x.csv.part", "x")
    code, found = verify(capsys, "--raw", "--quick", "--reference", reference)
    assert (code, found["findings"]["new"]) == (3, 1)
    assert found["statuses"]["not selected"]
    assert found["statuses"]["not in this mode"] == ["raw: the bucket objects"]
    with pytest.raises(SystemExit):
        cli.main(["verify", "--raw", "--quick", "--reference", str(reference)])
    text = capsys.readouterr().out
    assert "raw: REVIEW integrity firms/x.csv.part" in text
    assert "\nNew findings: 1\nDid not run: 0\nNot in this mode: 1 (raw: the bucket" in text


def test_a_stage_that_fails_or_cannot_run_does_not_stop_the_other_stages(
    release, capsys, monkeypatch
):
    reference = release.parent.parent
    again = OLD | {"path": "rebuilt: detections"}  # A finding of the store made again.
    write(release, "store/report.json", json.dumps(stand_in([OLD, NOTE, again], 4)))
    monkeypatch.setattr(store_commands, "check", lambda *paths: stand_in([OLD, NEW, NOTE], 4))
    monkeypatch.setattr(fusion_commands, "check", lambda *paths: stand_in([], 0))
    code, found = verify(
        capsys, "--store", "--fusion", "--raw", "--offline", "--reference", reference
    )
    store, fusion = found["checks"]["store"], found["checks"]["fusion"]
    # The failure of the store is established, and the review is new. The code is the highest.
    assert (code, store["status"], store["code"]) == (4, "ran", 4)
    assert (store["known"]["found"], store["known"]["unexpected"]) == (1, 1)
    assert found["findings"] == {"found": 1, "absent": 0, "new": 1}
    assert found["checks"]["raw"]["status"] == "ran"
    # The release has no approved report of the fusion: that check did not run. It is no pass.
    assert fusion["status"] == "did not run" and "report.json" in fusion["reason"]
    assert found["statuses"]["did not run"] == ["fusion"]
    # With the report, the fusion runs. An established finding that is absent is a review.
    write(release, "fusion/report.json", json.dumps(stand_in([OLD], 4)))
    code, found = verify(capsys, "--fusion", "--reference", reference)
    assert (code, found["checks"]["fusion"]["code"]) == (3, 3)
    assert found["findings"] == {"found": 0, "absent": 1, "new": 0}


def test_a_reference_with_no_release_runs_no_check(tmp_path, capsys):
    code, found = verify(capsys, "--raw", "--store", "--reference", tmp_path / "absent")
    assert code == 3 and found["statuses"]["did not run"] == ["raw", "store"]
    assert "has no such release" in found["checks"]["raw"]["reason"]
    code, found = verify(capsys, "--raw", "--release", 2, "--reference", tmp_path / "absent")
    assert code == 3 and found["reference"]["release"] is None


def make_models(release: Path, monkeypatch) -> dict:
    """The approved files of the two units, and stand-ins for the evidence and for the check."""
    seen = {"written": [], "options": []}
    for unit, tasks in (("pool", {"size": {}, "reach": {}}), ("forecast", {"forecast": {}})):
        protocol = {"tasks": tasks, "control": {"seed": 7}}
        protocol |= {"severity": {"years": [2023]}} if unit == "pool" else {}
        write(release, f"models/{unit}/protocol.json", json.dumps(protocol))
        write(release, f"models/{unit}/data-baseline.json", "{}")
        write(release, f"models/{unit}/report.json", json.dumps(stand_in([OLD], 4)))
        write(release, f"models/{unit}/control-report.json", json.dumps(stand_in([], 0)))
    write(release, "models/findings.json", "{}")
    write(release, "models/claims.json", "{}")

    def writer(folder: Path, seed: int | None) -> None:
        seen["written"].append((folder.name, seed))
        folder.mkdir(parents=True)

    def severity(year: int, folder: Path) -> None:
        seen["written"].append((folder.name, year))
        write(folder, f"{year}.csv", "")

    def check(chosen) -> dict:
        seen["options"].append(chosen)
        return stand_in([OLD | {"area": "size"}], 4)

    monkeypatch.setattr(evidence, "run", writer)
    monkeypatch.setattr(forecast_evidence, "run", writer)
    monkeypatch.setattr(severity_evidence, "run", severity)
    monkeypatch.setattr(model_commands, "check", check)
    return seen


@pytest.fixture
def models(release, monkeypatch) -> dict:
    return make_models(release, monkeypatch)


def test_the_models_stage_makes_the_evidence_one_time_and_runs_each_unit(
    release, models, tmp_path, capsys
):
    command = ("--models", "--reference", release.parent.parent, "--work", tmp_path / "work")
    code, found = verify(capsys, *command)
    assert code == 4 and len(found["checks"]) == 7
    assert models["written"] == [
        ("pool-evidence", None),
        ("severity", 2023),
        ("pool-control", 7),
        ("forecast-evidence", None),
        ("forecast-control", 7),
    ]
    first, control, forecast, _ = models["options"]
    # Only the run of the evidence of the pool has the store, the claims and the severity.
    assert first.store == config.STORE_PATH and first.claims.name == "claims.json"
    assert first.severity == tmp_path / "work" / "severity" and control.store is None
    assert control.approved.name == "control-report.json" and control.claims is None
    assert forecast.pool == tmp_path / "work" / "forecast-evidence" / "fronts"
    assert forecast.protocol.parent.name == "forecast" and len(first.protocol_sha256) == 64
    # A second run with the same work folder uses the evidence that is there.
    verify(capsys, *command)
    assert len(models["written"]) == 5


def test_one_chosen_model_runs_only_its_unit_and_only_its_checks(release, models, tmp_path, capsys):
    reference, work = release.parent.parent, tmp_path / "work"
    code, found = verify(capsys, "--model", "size", "--reference", reference, "--work", work)
    assert code == 4
    assert found["statuses"]["not selected"] == [
        "fusion",
        "models forecast control",
        "models forecast evidence",
        "raw",
        "store",
    ]
    first, control = models["options"]
    assert (first.only, first.store, first.claims, first.severity) == ("size", None, None, None)
    # The approved report has a finding of a different area: it does not apply to one model.
    assert found["checks"]["models pool evidence"]["known"]["listed"] == 0
