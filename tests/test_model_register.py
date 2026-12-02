"""Tests of the findings register of `chispa model-check`: an established scientific violation
blocks the scientific acceptance of a task or a claim, also when each check of it passes
(`docs/method.md` 11.47)."""

import pytest

from chispa.trust.model_check import model_commands, model_register
from chispa.trust.model_check.model_protocol import FAIL, NOT_CHECKED, PASS, ProtocolError
from tests import model_cases as cases


def finding(name: str, established: bool, tasks=(), claims=(), kind="SCIENTIFIC") -> dict:
    found = {"id": name, "kind": kind, "established": established, "text": f"the finding {name}"}
    return found | {"tasks": list(tasks), "claims": list(claims)}


@pytest.fixture
def files(tmp_path, monkeypatch) -> dict:
    return cases.approve(tmp_path, cases.world(tmp_path, monkeypatch, cases.make_part()))


def test_an_established_violation_blocks_a_task_that_passes_each_check(files, tmp_path):
    # Like F1 of Phase 4: M3 and M4 pass in their scope, and the register names the task.
    entries = [finding("F1", True, tasks=["ember"]), finding("F2", False, ["ember"], kind="RULE")]
    report = model_commands.check(
        cases.chosen(files | cases.register(tmp_path / "r.json", entries))
    )
    checks = report["tasks"]["ember"]["checks"]
    assert {one["outcome"] for one in checks.values()} == {PASS}
    assert report["acceptance"]["tasks"]["ember"] == {
        "status": "BLOCKED",
        "reasons": ["F1: an established violation", "F2: an open rule finding"],
    }
    assert report["code"] == 4 and report["result"].startswith("FAIL")
    levels = {(one["path"], one["level"]) for one in report["findings"]}
    assert levels == {("F1", "fail"), ("F2", "review")}


def test_an_open_finding_is_a_review_and_no_finding_gives_no_block(files, tmp_path):
    report = model_commands.check(cases.chosen(files))
    assert report["acceptance"]["tasks"]["ember"] == {"status": "NOT BLOCKED", "reasons": []}
    assert report["code"] == 0
    entries = [finding("F9", False, tasks=["ember"], kind="MISSING")]
    report = model_commands.check(
        cases.chosen(files | cases.register(tmp_path / "r.json", entries))
    )
    assert report["acceptance"]["tasks"]["ember"]["status"] == "NOT BLOCKED"
    assert report["code"] == 3


def test_a_run_with_no_register_has_no_acceptance_and_is_never_a_pass(files):
    report = model_commands.check(cases.chosen(files, findings=None, findings_sha256=None))
    assert report["code"] == 3
    assert [one["text"] for one in report["findings"]] == [model_register.NO_REGISTER]


def test_the_status_of_a_claim_and_of_a_negative_control():
    report = {"evidence": {"control": None}, "tasks": {}}
    report["claims"] = {"a": {"outcome": PASS}, "b": {"outcome": NOT_CHECKED}}
    report["claims"]["c"] = {"outcome": FAIL}
    register = {"path": "r.json", "sha256": "0" * 64, "findings": [finding("F12", True, [], "a")]}
    found = model_register.acceptance(report, register)["claims"]
    assert {name: one["status"] for name, one in found.items()} == {
        "a": "BLOCKED",
        "b": "NOT CHECKED",
        "c": "BLOCKED",
    }
    report["evidence"]["control"] = 7
    control = model_register.acceptance(report, register)
    assert control["claims"] == {} and model_register.findings(control) == []


def test_a_register_that_is_not_valid_stops_the_check(tmp_path):
    for entries, message in (
        ([finding("F2", True, kind="RULE")], "only a scientific finding"),
        ([finding("F1", True), finding("F1", False)], "its own id"),
        ([finding("F1", True) | {"tasks": "ember"}], "a list of names"),
    ):
        files = cases.register(tmp_path / "r.json", entries)
        with pytest.raises(ProtocolError, match=message):
            model_register.read_register(files["findings"], files["findings_sha256"])
    with pytest.raises(ProtocolError, match="together"):
        model_register.read_register(tmp_path / "r.json", None)


def test_a_part_with_no_fit_is_a_task_and_a_finding_out_of_the_run_is_listed():
    report = {"evidence": {"control": None}, "tasks": {}, "claims": {}}
    report["severity"] = {"2023": {"outcome": PASS}}
    entries = [finding("F20", True, tasks=["severity"]), finding("F13", True, tasks=["forecast"])]
    register = {"path": "r.json", "sha256": "0" * 64, "findings": entries}
    found = model_register.acceptance(report, register)
    assert found["tasks"]["severity"]["status"] == "BLOCKED"
    assert [one.path for one in model_register.findings(found)] == ["F20"]
    assert [one["id"] for one in found["not_in_run"]] == ["F13"]
    assert "  findings that name no task and no claim of this run: F13" in model_register.lines(
        found
    )


def test_a_finding_with_no_id_stops_the_check(tmp_path):
    files = cases.register(tmp_path / "r.json", [finding("F1", True) | {"id": None}])
    with pytest.raises(ProtocolError, match="needs an id"):
        model_register.read_register(files["findings"], files["findings_sha256"])


def test_the_outcomes_and_inputs_of_the_pool_are_checks_of_each_task():
    report = {"evidence": {"control": None}, "claims": {}}
    report["tasks"] = {"ember": {"checks": {"M3": {"outcome": PASS}}}}
    register = {"path": "r.json", "sha256": "0" * 64, "findings": []}
    report["outcomes"] = {"2024": {"outcome": PASS}, "all": {"outcome": NOT_CHECKED}}
    found = model_register.acceptance(report, register)["tasks"]["ember"]
    assert found == {"status": "NOT CHECKED", "reasons": ["outcomes all NOT CHECKED"]}
    report["inputs"] = {"2024": {"outcome": FAIL}}
    found = model_register.acceptance(report, register)["tasks"]["ember"]
    assert found["status"] == "BLOCKED" and found["reasons"][0] == "inputs 2024 FAIL"
    # With no register, each task and claim is NOT CHECKED, also in the JSON form.
    found = model_register.acceptance(report, None)["tasks"]["ember"]
    assert found == {"status": "NOT CHECKED", "reasons": [model_register.NO_REGISTER]}
