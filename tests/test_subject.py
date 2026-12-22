"""Tests of `chispa verify --subject`: a clean copy examines a different copy, with no code of it.

In each other test, the fixture of `conftest.py` gives `config.py` absolute paths in the folder of
the test. Here the paths are relative, as they are outside a test: the folder of the command, or
the subject, says which copy they are. The command starts in an empty folder, thus a relative
path never is a path of this repository.
"""

import json
import shutil
from pathlib import Path

import pytest

from chispa import cli, config
from chispa.trust import identity
from tests.conftest import PATHS
from tests.test_raw_files import make_manifest, make_raw, write
from tests.test_verify import approve, make_models, verify

PLACES = ("--reference", "../reference", "--subject", "../subject")


@pytest.fixture(autouse=True)
def approved(monkeypatch) -> None:
    approve(monkeypatch)


@pytest.fixture
def subject(tmp_path, monkeypatch) -> Path:
    """A copy with a raw folder in `subject/`, its release in `reference/`, and the command in
    the empty folder `start/`."""
    for name, value in PATHS.items():
        monkeypatch.setattr(config, name, value)
    folder = tmp_path / "subject"
    manifest, _ = make_manifest(make_raw(folder / "data" / "raw"), tmp_path / "made")
    release = tmp_path / "reference" / "releases" / "1"
    write(release, "raw/manifest.json", manifest.read_bytes())
    write(release, "raw/known-findings.json", json.dumps({"known": []}))
    (tmp_path / "start").mkdir()
    monkeypatch.chdir(tmp_path / "start")
    return folder.resolve()


def test_the_subject_is_examined_and_not_the_copy_of_the_start(subject, capsys, monkeypatch):
    start = Path.cwd()
    # A path that the person gives is relative to the folder of the start.
    code, found = verify(capsys, "--raw", "--quick", *PLACES)
    assert (code, found["checks"]["raw"]["status"]) == (0, "ran")
    assert (found["subject"], found["reference"]["release"]) == (str(subject), 1)
    assert found["findings"] == {"found": 0, "absent": 0, "new": 0}
    # With no subject, the copy is the folder of the start: it has no raw folder.
    monkeypatch.chdir(start)
    code, found = verify(capsys, "--raw", "--quick", "--reference", "../reference")
    assert code != 0 and found["subject"] is None


def test_a_subject_with_the_code_of_the_run_stops_the_command(subject, monkeypatch):
    monkeypatch.setattr(identity, "PACKAGE", subject / "src" / "chispa")
    with pytest.raises(SystemExit) as stop:
        cli.main(["verify", "--raw", "--quick", *PLACES])
    assert "are relative or in the subject" in str(stop.value.code)
    assert "a clean copy of `main`" in str(stop.value.code) and Path.cwd().name == "start"


def test_a_program_zerotrust_in_the_subject_stops_the_command(subject, monkeypatch):
    program = write(subject, "bin/zerotrust", "#!/bin/sh\necho PASS seal 1\n")
    program.chmod(0o755)
    monkeypatch.setattr(config, "ZEROTRUST", str(program))
    with pytest.raises(SystemExit) as stop:
        cli.main(["verify", "--raw", "--quick", *PLACES])
    assert "zerotrust must be outside it" in str(stop.value.code)


def test_no_evidence_comes_from_a_pickle_file_that_the_release_does_not_have(
    subject, tmp_path, capsys, monkeypatch
):
    start, release = Path.cwd(), tmp_path / "reference" / "releases" / "1"
    models = make_models(release, monkeypatch)
    write(release, "models/artifacts/reach.pkl", b"the approved trees")
    write(subject, "data/models/reach.pkl", b"the approved trees")
    code, found = verify(capsys, "--models", "--work", "../work", *PLACES)
    assert len(models["written"]) == 5 and found["statuses"]["did not run"] == []
    # A different pickle file can run code when a writer opens it: no writer starts.
    monkeypatch.chdir(start)
    shutil.rmtree(tmp_path / "work")
    models["written"].clear()
    write(subject, "data/models/reach.pkl", b"bytes that no person approved")
    code, found = verify(capsys, "--models", "--work", "../work", *PLACES)
    assert (code, models["written"]) == (3, []) and len(found["statuses"]["did not run"]) == 4
    for name in found["statuses"]["did not run"]:
        assert "not a file of the release (reach.pkl)" in found["checks"][name]["reason"]


def test_the_report_names_the_subject_and_its_source_files(subject, tmp_path, capsys):
    listed = identity.listed()
    count, name = len(listed), sorted(listed)[0]
    source = {"commit": "abc1234", "files": listed}
    write(tmp_path / "reference" / "releases" / "1", "source.json", json.dumps(source))
    write(subject, f"src/chispa/{name}", "a changed file of the subject")
    with pytest.raises(SystemExit):
        cli.main(["verify", "--raw", "--quick", *PLACES])
    text = capsys.readouterr().out
    assert f"Subject: {subject}. Its code does not run." in text
    same = "files are those of the release (commit abc1234): 0 differs, 0 absent, 0 new."
    assert f"Source: {count} of {count} {same}" in text
    theirs = f"(commit abc1234): 1 differs, {count - 1} absent, 0 new."
    assert f"Source of the subject: 0 of {count} files are those of the release {theirs}" in text
    assert "NOT AUTHORITATIVE" not in text  # The changed file of the subject does not run.
