"""Tests of the identity of the copy: its source files and its data files against a release."""

import hashlib
import json
from pathlib import Path

import pytest

from chispa import cli, config
from chispa.trust import identity
from tests.test_raw_files import write
from tests.test_verify import approve, make_release


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def package(tmp_path, monkeypatch) -> Path:
    """A small package in the place of `src/chispa`: four files, one of them of the verifier."""
    folder = tmp_path / "package"
    for name in ("cli.py", "parts/size.py", "trust/verify.py", "new.py"):
        write(folder, name, f"the text of {name}")
    write(folder, "__pycache__/cli.pyc", "not a source file")
    write(folder, "trust/.DS_Store", "a hidden file of the file manager: not a source file")
    monkeypatch.setattr(identity, "PACKAGE", folder)
    return folder


def test_source_files_that_differ_from_the_release_are_named(package, tmp_path):
    release = tmp_path / "release"
    assert identity.source(release)["status"] == identity.UNKNOWN  # No `source.json`.
    files = {"cli.py": sha256("the text of cli.py"), "parts/size.py": sha256("an older text")}
    files |= {"trust/verify.py": sha256("an older verifier"), "gone.py": sha256("x")}
    write(release, "source.json", json.dumps({"commit": "abc1234", "files": files}))
    found = identity.source(release)
    assert (found["same"], found["files"], found["commit"]) == (1, 4, "abc1234")
    assert found["differs"] == ["parts/size.py", "trust/verify.py"]
    assert (found["absent"], found["new"]) == (["gone.py"], ["new.py"])
    # A changed file of the check layer: this run is not the check that the owner approved.
    assert found["verifier"] == ["trust/verify.py"]
    assert set(identity.listed()) == {"cli.py", "parts/size.py", "trust/verify.py", "new.py"}


def test_data_files_are_compared_only_for_the_stages_that_read_them(tmp_path):
    release = tmp_path / "release"
    pool = {"2024.csv": sha256("rows"), "2025.csv": sha256("rows"), "2026.csv": sha256("rows")}
    baseline = {"pool": pool, "sources": {"store": f"{sha256('store')} (a copy)"}}
    write(release, "models/pool/data-baseline.json", json.dumps(baseline))
    write(release, "models/forecast/data-baseline.json", json.dumps({"pool": {"f.csv": "x"}}))
    write(release, "models/artifacts/size.json", "a model")
    write(config.POOL_DIR, "2024.csv", "rows")
    write(config.POOL_DIR, "2026.csv", "rows and new live rows")
    write(config.MODELS_DIR, "size.json", "a model")
    write(config.STORE_PATH.parent, config.STORE_PATH.name, "a store with new rows")
    assert identity.data(release, ["raw"]) == {}
    assert identity.data(release, ["fusion"]) == {"store": "differs"}
    assert identity.data(release, ["models"]) == {
        "pool/2024.csv": "same",
        "pool/2025.csv": "absent",
        "pool/2026.csv": "differs",
        "models/size.json": "same",
        "store": "differs",
    }


def test_the_report_gives_the_identity_and_it_does_not_change_the_exit_code(
    package, tmp_path, capsys, monkeypatch
):
    approve(monkeypatch)
    release = make_release(tmp_path)
    files = {"cli.py": sha256("the text of cli.py"), "trust/verify.py": sha256("older")}
    write(release, "source.json", json.dumps({"commit": "abc1234", "files": files}))
    arguments = ["verify", "--raw", "--quick", "--reference", str(release.parent.parent)]
    with pytest.raises(SystemExit) as stop:
        cli.main([*arguments, "--json"])
    found = json.loads(capsys.readouterr().out)
    assert stop.value.code == 0 and found["identity"]["data"] == {}
    assert found["identity"]["source"]["verifier"] == ["trust/verify.py"]
    with pytest.raises(SystemExit):
        cli.main(arguments)
    text = capsys.readouterr().out
    assert "Source: 1 of 2 files are those of the release (commit abc1234)" in text
    assert "NOT AUTHORITATIVE: files of the verifier are not those of the release" in text


# The review of pull request 70. Each test below fails on the code of commit d47c98e.


def test_the_file_of_the_commands_is_a_file_of_the_verifier(package, tmp_path):
    release = tmp_path / "release"
    files = {"cli.py": sha256("an older selection of the evidence")}
    write(release, "source.json", json.dumps({"commit": "abc1234", "files": files}))
    assert "cli.py" in identity.source(release)["verifier"]


def test_a_file_that_this_run_cannot_read_is_not_absent(tmp_path):
    release = tmp_path / "release"
    baseline = {"pool": {}, "sources": {"store": f"{sha256('store')} (a copy)"}}
    write(release, "models/pool/data-baseline.json", json.dumps(baseline))
    assert identity.data(release, ["fusion"]) == {"store": "absent"}
    config.STORE_PATH.mkdir(parents=True)  # A folder in the place of the store: it is there.
    assert identity.data(release, ["fusion"])["store"].startswith("not read (")


def test_a_data_baseline_with_no_list_of_pool_files_gives_a_line(tmp_path):
    release = tmp_path / "release"
    write(release, "models/pool/data-baseline.json", json.dumps({"pool": ["2024.csv"]}))
    found = identity.data(release, ["models"])
    assert found["pool"] == "not named by the release: data-baseline.json has no list of pool files"


def test_a_release_with_no_source_list_is_not_authoritative(package, tmp_path, capsys, monkeypatch):
    approve(monkeypatch)
    release = make_release(tmp_path)
    with pytest.raises(SystemExit):
        cli.main(["verify", "--raw", "--quick", "--reference", str(release.parent.parent)])
    text = capsys.readouterr().out
    assert "Source: not compared: the release has no valid source.json" in text
    assert "NOT AUTHORITATIVE: the files of the verifier are not compared with a release." in text
