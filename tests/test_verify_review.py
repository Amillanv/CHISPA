"""Tests for the findings of the two reviews of pull request 68: the command `chispa verify`.

Each test of the first review fails on the code of commit ff1153e. A small report stands in for
the check of the store, of the fusion and of the models, as in `test_verify.py`.
"""

import argparse
import json

import pytest

from chispa import cli, config
from chispa.evaluation import evidence as evidence_writer
from chispa.trust import commands as trust_commands
from chispa.trust import fusion_commands, reference, store_commands
from chispa.trust.model_check import model_commands
from chispa.trust.model_check.model_protocol import ProtocolError
from tests.test_raw_files import write
from tests.test_verify import OLD, approve, make_models, make_release, stand_in, verify

BUCKET = {"area": "bucket", "path": "firms/a.csv", "level": "review", "text": "no MD5"}


@pytest.fixture(autouse=True)
def approved(monkeypatch):
    approve(monkeypatch)


@pytest.fixture
def release(tmp_path):
    return make_release(tmp_path)


@pytest.fixture
def models(release, monkeypatch):
    return make_models(release, monkeypatch)


def test_an_error_of_the_control_keeps_the_failure_of_the_evidence(
    release,
    models,
    tmp_path,
    capsys,
    monkeypatch,
):
    def check(chosen) -> dict:
        if chosen.evidence.name == "pool-control":
            raise ProtocolError("the control used a different seed")
        return stand_in([OLD] if chosen.evidence.name == "pool-evidence" else [], 0)

    monkeypatch.setattr(model_commands, "check", lambda chosen: check(chosen) | {"code": 4})
    arguments = ("--models", "--reference", release.parent.parent, "--work", tmp_path / "work")
    code, found = verify(capsys, *arguments)
    evidence, control = (found["checks"][f"models pool {run}"] for run in ("evidence", "control"))
    assert (evidence["status"], evidence["code"]) == ("ran", 4)
    assert control["status"] == "did not run" and "different seed" in control["reason"]
    assert code == 4 and found["statuses"]["did not run"] == ["models pool control"]


def test_a_protocol_that_is_not_valid_stops_only_its_unit(release, models, tmp_path, capsys):
    arguments = ("--models", "--reference", release.parent.parent, "--work", tmp_path / "work")
    for bad in ("{", '{"tasks": {"size": {}}}', '{"tasks": [], "control": {"seed": 7}}'):
        write(release, "models/pool/protocol.json", bad)
        code, found = verify(capsys, *arguments)
        pool, forecast = (
            found["checks"][f"models {unit} evidence"] for unit in ("pool", "forecast")
        )
        assert pool["status"] == "did not run" and "protocol.json" in pool["reason"], bad
        assert forecast["status"] == "ran" and code == 4, bad


def test_an_approved_report_that_is_not_valid_stops_only_its_check(
    release,
    models,
    tmp_path,
    capsys,
    monkeypatch,
):
    reference_dir = release.parent.parent
    no_path = {key: value for key, value in OLD.items() if key != "path"}
    write(release, "store/report.json", json.dumps(stand_in([no_path], 4)))
    write(release, "fusion/report.json", json.dumps(stand_in([], 0)))
    monkeypatch.setattr(store_commands, "check", lambda *paths: stand_in([OLD], 4))
    monkeypatch.setattr(fusion_commands, "check", lambda *paths: stand_in([], 0))
    code, found = verify(capsys, "--store", "--fusion", "--reference", reference_dir)
    assert found["checks"]["store"]["status"] == "did not run"
    assert "report.json" in found["checks"]["store"]["reason"]
    assert (code, found["checks"]["fusion"]["status"]) == (3, "ran")
    # The same for one run of the models: the other run of the unit keeps its result.
    write(release, "models/pool/control-report.json", json.dumps(stand_in([no_path], 4)))
    code, found = verify(capsys, "--models", "--reference", reference_dir, "--work", tmp_path / "w")
    assert found["checks"]["models pool control"]["status"] == "did not run"
    assert (code, found["checks"]["models pool evidence"]["status"]) == (4, "ran")


def test_a_known_finding_of_the_bucket_is_not_absent_when_the_bucket_did_not_run(release, capsys):
    known = {"known": [BUCKET | {"evidence": "the bucket list of 2026-12-01"}]}
    write(release, "raw/known-findings.json", json.dumps(known))
    code, found = verify(capsys, "--raw", "--quick", "--reference", release.parent.parent)
    assert found["findings"] == {"found": 0, "absent": 0, "new": 0}
    assert found["statuses"]["not in this mode"] == ["raw: the bucket objects"]


def test_the_report_names_the_comparisons_that_need_a_diagnostic_command(release, capsys):
    reference_dir = release.parent.parent
    code, found = verify(capsys, "--raw", "--store", "--quick", "--reference", reference_dir)
    assert [text.split(":")[0] for text in found["not in this command"]] == ["raw", "store"]
    assert "raw-check --copy" in found["not in this command"][0]
    assert "store-check --rebuilt" in found["not in this command"][1]
    code, found = verify(capsys, "--fusion", "--quick", "--reference", reference_dir)
    assert found["not in this command"] == []
    with pytest.raises(SystemExit):
        cli.main(["verify", "--raw", "--quick", "--reference", str(reference_dir)])
    assert "Not in this command: 1 (raw: " in capsys.readouterr().out


def test_a_work_folder_in_the_copy_or_in_the_reference_stops_the_command(
    release,
    models,
    tmp_path,
    capsys,
):
    reference_dir = release.parent.parent
    for work in (config.DATA_DIR / "work", config.RESULTS_DIR, reference_dir / "work"):
        with pytest.raises(SystemExit) as stop:
            cli.main(["verify", "--models", "--reference", str(reference_dir), "--work", str(work)])
        assert "outside" in str(stop.value.code), work
    assert models["written"] == [] and not (config.DATA_DIR / "work").exists()


def test_a_unit_with_no_chosen_model_needs_no_approved_report(release, models, tmp_path, capsys):
    (release / "models" / "forecast" / "control-report.json").unlink()
    arguments = ("--reference", release.parent.parent, "--work", tmp_path / "work")
    code, found = verify(capsys, "--model", "size", *arguments)
    assert found["checks"]["models forecast control"]["status"] == "not selected"
    assert found["statuses"]["did not run"] == [] and code == 4


def test_a_model_that_no_protocol_has_stops_the_command(release, models, tmp_path, capsys):
    arguments = ["--reference", str(release.parent.parent), "--work", str(tmp_path / "work")]
    with pytest.raises(SystemExit) as stop:
        cli.main(["verify", "--model", "absent", *arguments])
    assert "no model absent" in str(stop.value.code) and "forecast, reach, size" in str(
        stop.value.code
    )
    assert models["options"] == []


def test_a_release_is_a_folder_with_a_plain_number(tmp_path):
    releases = tmp_path / "releases"
    (releases / "1").mkdir(parents=True)
    assert reference.release(tmp_path, None) == releases / "1"
    # A file with a number, a number with a zero at its start and a sign are not releases.
    write(releases, "9", "x")
    for name in ("02", "²", "-3", "x"):
        (releases / name).mkdir()
    assert reference.release(tmp_path, None) == releases / "1"
    assert reference.release(tmp_path, 2) is None and reference.release(tmp_path, 9) is None
    (releases / "10").mkdir()
    assert reference.release(tmp_path, None) == releases / "10"


# The second review of pull request 68. Each test below fails on the code of commit c97870f.


def test_a_missing_control_report_keeps_the_failure_of_the_evidence(
    release, models, tmp_path, capsys
):
    (release / "models" / "pool" / "control-report.json").unlink()
    arguments = ("--models", "--reference", release.parent.parent, "--work", tmp_path / "work")
    code, found = verify(capsys, *arguments)
    evidence, control = (found["checks"][f"models pool {run}"] for run in ("evidence", "control"))
    assert (evidence["status"], evidence["code"]) == ("ran", 4)
    assert control["status"] == "did not run" and "control-report.json" in control["reason"]
    assert code == 4


def test_a_writer_that_fails_stops_only_the_run_of_its_evidence(
    release, models, tmp_path, capsys, monkeypatch
):
    def writer(folder, seed) -> None:
        if seed is not None:
            raise RuntimeError("The pool has no rows. Run `chispa pool` first.")
        folder.mkdir(parents=True)

    monkeypatch.setattr(evidence_writer, "run", writer)
    arguments = ("--models", "--reference", release.parent.parent, "--work", tmp_path / "work")
    code, found = verify(capsys, *arguments)
    evidence, control = (found["checks"][f"models pool {run}"] for run in ("evidence", "control"))
    assert (evidence["status"], code) == ("ran", 4)
    assert control["status"] == "did not run" and "Run `chispa pool` first" in control["reason"]


def test_one_chosen_model_does_not_need_the_claims(release, models, tmp_path, capsys):
    (release / "models" / "claims.json").unlink()
    arguments = ("--reference", release.parent.parent, "--work", tmp_path / "work")
    code, found = verify(capsys, "--model", "size", *arguments)
    assert found["checks"]["models pool evidence"]["status"] == "ran"
    assert found["checks"]["models pool control"]["status"] == "ran" and code == 4
    # With no chosen model, the run of the evidence reads the claims: only that run stops.
    code, found = verify(capsys, "--models", *arguments)
    assert found["checks"]["models pool evidence"]["status"] == "did not run"
    assert found["checks"]["models pool control"]["status"] == "ran"


def test_a_stage_flag_with_one_chosen_model_keeps_its_stage(release, models, tmp_path, capsys):
    arguments = ("--reference", release.parent.parent, "--work", tmp_path / "work")
    code, found = verify(capsys, "--raw", "--model", "size", *arguments)
    assert found["checks"]["raw"]["status"] == "ran"
    assert found["checks"]["models pool evidence"]["status"] == "ran"
    assert found["statuses"]["not selected"] == [
        "fusion",
        "models forecast control",
        "models forecast evidence",
        "store",
    ]


def test_the_trust_layer_makes_no_evidence(release, models, tmp_path, capsys):
    reference_dir, work = release.parent.parent, tmp_path / "work"
    chosen = cli_options("--models", "--json", "--reference", reference_dir, "--work", work)
    with pytest.raises(SystemExit) as stop:
        trust_commands.run(chosen)
    found = json.loads(capsys.readouterr().out)
    # With no call of the command line, no writer runs: each run says that its evidence is absent.
    assert models["written"] == [] and not work.exists() and stop.value.code == 3
    for name in found["statuses"]["did not run"]:
        assert "is absent" in found["checks"][name]["reason"], name
    assert len(found["statuses"]["did not run"]) == 4
    # The plan names what the command line must make, in the sequence of the runs.
    assert [(writer, path.name) for writer, _, path in trust_commands.evidence(chosen)] == [
        ("pool", "pool-evidence"),
        ("severity", "2023.csv"),
        ("pool", "pool-control"),
        ("forecast", "forecast-evidence"),
        ("forecast", "forecast-control"),
    ]


def cli_options(*arguments):
    """The options of `chispa verify`, as the command line reads them."""
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command")
    trust_commands.add_commands(commands)
    return parser.parse_args(["verify", *map(str, arguments)])
