"""Tests of the seal of the reference folder: `chispa verify` reads only an approved reference.

A small program stands in for zerotrust: it records how it was started, prints one line and
stops with a status. The tests of zerotrust itself are in its own repository.
"""

import json
from pathlib import Path

import pytest

from chispa import cli, config
from chispa.trust import raw_check, seal
from tests.test_raw_files import write
from tests.test_verify import make_release

KEY = "SHA256:cH2WUjnGknejp3G9FQlteOGX/Y67WvlLgNpfIBt9VOI"


def program(tmp_path: Path, line: str, status: int) -> Path:
    """A program that writes its arguments, its folder and its variable HOME to a file."""
    seen = tmp_path / "seen.txt"
    text = f'#!/bin/sh\necho "$@" > {seen}\npwd >> {seen}\necho "home:$HOME" >> {seen}\n'
    path = write(tmp_path, "zerotrust-stand-in", text + f'echo "{line}"\nexit {status}\n')
    path.chmod(0o755)
    return path


def two_verdicts(tmp_path: Path, line: str, status: int) -> Path:
    """A program that gives PASS the first time, and this line and status each later time."""
    count = tmp_path / "count.txt"
    text = f'#!/bin/sh\necho x >> {count}\nif [ "$(wc -l < {count})" -gt 1 ]; then\n'
    text += f'  echo "{line}"\n  exit {status}\nfi\necho "PASS seal 3 {KEY}"\nexit 0\n'
    path = write(tmp_path, "zerotrust-two-verdicts", text)
    path.chmod(0o755)
    return path


@pytest.fixture
def reference(tmp_path, monkeypatch) -> Path:
    monkeypatch.setattr(config, "REFERENCE_KEY", KEY)
    monkeypatch.setattr(config, "REFERENCE_SEAL", 3)
    return make_release(tmp_path).parent.parent


def verify(capsys, reference: Path, anchor: Path) -> tuple[int, dict]:
    arguments = ["--raw", "--quick", "--json", "--reference", str(reference)]
    with pytest.raises(SystemExit) as stop:
        cli.main(["verify", *arguments, "--anchor", str(anchor)])
    return stop.value.code, json.loads(capsys.readouterr().out)


def test_a_seal_that_passes_lets_the_checks_read_the_reference(
    reference, tmp_path, capsys, monkeypatch
):
    line = f"PASS seal 3 {KEY}"
    monkeypatch.setattr(config, "ZEROTRUST", str(program(tmp_path, line, 0)))
    code, found = verify(capsys, reference, tmp_path / "anchor")
    assert (code, found["checks"]["raw"]["status"]) == (0, "ran")
    assert found["reference"]["seal"] | {"program": None} == {
        "verdict": "PASS",
        "lines": [line],
        "more_lines": 0,
        "key": KEY,
        "seal_at_least": 3,
        "program": None,
        "status": 0,
        "after": {"verdict": "PASS", "lines": [line]},  # The second verdict, after the checks.
    }
    # zerotrust gets the anchor, the fingerprint and the lowest number of the configuration. It
    # starts in the reference folder, with no variable of the shell.
    arguments, folder, home = (tmp_path / "seen.txt").read_text().splitlines()
    anchor = (tmp_path / "anchor").resolve()
    assert arguments == f"verify --anchor {anchor} --fingerprint {KEY} --seal-at-least 3"
    assert Path(folder).resolve() == reference.resolve() and home == "home:"


@pytest.mark.parametrize(
    ("line", "status", "verdict", "code"),
    [
        ("FAIL releases/1/raw/manifest.json: changed, block 1", 1, "FAIL", 4),
        ("FAIL releases/1/raw/known-findings.json: absent", 1, "FAIL", 4),
        ("FAIL key of the anchor: expected the fingerprint A, found B", 1, "FAIL", 4),
        ("ERROR the anchor is not a folder. Make it outside the project.", 2, "NOT DONE", 3),
        ("stopped", 9, "NOT DONE", 3),
    ],
)
def test_a_reference_with_no_pass_of_the_seal_is_not_read(
    reference, tmp_path, capsys, monkeypatch, line, status, verdict, code
):
    def read(*arguments):
        raise AssertionError("a check read a reference that the owner did not approve")

    monkeypatch.setattr(raw_check, "run", read)
    monkeypatch.setattr(config, "ZEROTRUST", str(program(tmp_path, line, status)))
    found_code, found = verify(capsys, reference, tmp_path / "anchor")
    assert (found_code, found["reference"]["seal"]["verdict"]) == (code, verdict)
    assert found["checks"]["raw"]["status"] == "did not run"
    assert found["checks"]["raw"]["reason"] == f"the reference is not approved: {line}"
    assert found["reference"]["release"] is None


def test_no_key_and_no_program_give_no_verdict(reference, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(config, "ZEROTRUST", "a-program-that-is-not-there")
    code, found = verify(capsys, reference, tmp_path / "anchor")
    assert (code, found["reference"]["seal"]["verdict"]) == (3, "NOT DONE")
    assert "is not in the PATH" in found["checks"]["raw"]["reason"]
    # With no fingerprint in the configuration, zerotrust does not start: no anchor approves itself.
    monkeypatch.setattr(config, "ZEROTRUST", str(program(tmp_path, f"PASS seal 3 {KEY}", 0)))
    monkeypatch.setattr(config, "REFERENCE_KEY", None)
    code, found = verify(capsys, reference, tmp_path / "anchor")
    assert (code, found["reference"]["seal"]["verdict"]) == (3, "NOT DONE")
    assert "REFERENCE_KEY" in found["checks"]["raw"]["reason"]
    assert not (tmp_path / "seen.txt").exists()
    assert seal.examine(tmp_path / "absent", tmp_path / "anchor")["verdict"] == "NOT DONE"


# The review of pull request 69. Each test below fails on the code of commit e9ab3ca.


def test_the_program_has_an_absolute_path_and_is_not_in_the_reference(
    reference, tmp_path, capsys, monkeypatch
):
    line = f"PASS seal 3 {KEY}"
    program(tmp_path, line, 0)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(config, "ZEROTRUST", "./zerotrust-stand-in")  # A name with no full path.
    code, found = verify(capsys, reference, tmp_path / "anchor")
    assert (code, found["reference"]["seal"]["verdict"]) == (0, "PASS")
    assert found["reference"]["seal"]["program"] == str((tmp_path / "zerotrust-stand-in").resolve())
    # A program in the reference folder is a file that an agent can write there: it gets no start.
    inside = program(reference, line, 0)
    monkeypatch.setattr(config, "ZEROTRUST", str(inside))
    code, found = verify(capsys, reference, tmp_path / "anchor")
    assert (code, found["reference"]["seal"]["verdict"]) == (3, "NOT DONE")
    assert "is in the reference folder" in found["checks"]["raw"]["reason"]


def test_a_reference_that_changes_during_the_checks_is_a_failure(
    reference, tmp_path, capsys, monkeypatch
):
    # The first verdict is PASS. The second verdict, after the checks, finds a changed file.
    line = "FAIL releases/1/raw/manifest.json: changed, block 1"
    monkeypatch.setattr(config, "ZEROTRUST", str(two_verdicts(tmp_path, line, 1)))
    code, found = verify(capsys, reference, tmp_path / "anchor")
    assert found["checks"]["raw"]["status"] == "ran" and code == 4
    assert found["reference"]["seal"]["verdict"] == "PASS"
    assert found["reference"]["seal"]["after"] == {"verdict": "FAIL", "lines": [line]}
    assert found["version"] == 3


# The review of pull request 70. Each test below fails on the code of commit d47c98e.


def test_a_different_seal_after_the_checks_is_a_failure(reference, tmp_path, capsys, monkeypatch):
    # A new seal comes during the checks: zerotrust gives PASS two times, for two seals.
    monkeypatch.setattr(config, "ZEROTRUST", str(two_verdicts(tmp_path, f"PASS seal 4 {KEY}", 0)))
    code, found = verify(capsys, reference, tmp_path / "anchor")
    text = f"a different seal: PASS seal 3 {KEY} before the checks, PASS seal 4 {KEY} after them"
    assert code == 4 and found["checks"]["raw"]["status"] == "ran"
    assert found["reference"]["seal"]["after"] == {"verdict": "FAIL", "lines": [text]}


def test_no_second_verdict_is_a_check_that_did_not_run(reference, tmp_path, capsys, monkeypatch):
    line = "ERROR the anchor is not a folder"
    monkeypatch.setattr(config, "ZEROTRUST", str(two_verdicts(tmp_path, line, 2)))
    code, found = verify(capsys, reference, tmp_path / "anchor")
    # No verdict is not a failure and not a pass: the exit code is 3, and the count says why.
    assert (code, found["reference"]["seal"]["after"]["verdict"]) == (3, "NOT DONE")
    assert found["statuses"]["did not run"] == ["the seal after the checks"]
    (tmp_path / "count.txt").unlink()
    arguments = ["verify", "--raw", "--quick", "--reference", str(reference)]
    with pytest.raises(SystemExit):
        cli.main([*arguments, "--anchor", str(tmp_path / "anchor")])
    text = capsys.readouterr().out
    assert f"Seal after the checks: NOT DONE: {line}" in text and "Did not run: 1" in text
    assert "A file changed" not in text  # The run does not know that.
