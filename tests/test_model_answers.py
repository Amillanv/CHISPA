"""Tests of the check T7 of `chispa model-check`: the saved live answers, and their test time."""

import json
from pathlib import Path

from chispa.trust.model_check import model_answers

SPEC = {"seen_until": "2026-09-02T00:00:00+00:00", "late_s": 3600}


def answer(folder: Path, name: str, times: tuple[str, str, str], mark: str | None) -> None:
    """Write an answer file: `times` has the moment, the time when CHISPA made it and the start
    of the alert."""
    moment, made, started = times
    body = {"moment_at": moment, "made_at": made, "first_available_at": started}
    body |= {"parts": {"ember": {"rank": 0.5, "model": mark}}} if mark else {"no_answer": "a part"}
    (folder / f"{name}.json").write_text(json.dumps(body))


def at(moment: str, made: str, started: str | None = None) -> tuple[str, str, str]:
    return moment, made, started or moment


def test_the_counts_of_the_saved_answers(tmp_path):
    folder = tmp_path / "answers" / "2026"
    folder.mkdir(parents=True)
    # On time and of the file of now; late and of an older file; before the time of the test; none.
    answer(folder, "a", at("2026-10-30T10:00:00+00:00", "2026-10-30T10:01:00+00:00"), "now")
    answer(folder, "b", at("2026-10-30T10:00:00+00:00", "2026-11-29T22:00:00+00:00"), "old")
    answer(folder, "c", at("2026-08-30T10:00:00+00:00", "2026-08-30T10:00:30+00:00"), "now")
    answer(folder, "d", at("2026-10-30T10:00:00+00:00", "2026-10-30T10:01:00+00:00"), None)
    found = model_answers.check(tmp_path / "answers", {"ember": "now"}, tmp_path, SPEC)
    assert found["counts"] == {
        "files with answers": 3,
        "files with no answer": 1,
        "made late": 1,
        "made before its moment": 0,
        "alerts that started after the time of the test": 2,
        "files with the start of the alert after the moment": 0,
        "files with an answer that is not valid": 0,
        "ember: answers of the model file of now": 2,
        "ember: answers of an older file (old)": 1,
        model_answers.KNOWN: 0,
        model_answers.HELD_OUT: 1,
    }
    # T7 counts and classifies. It compares no value: it is never a pass, also with known outcomes.
    wanted = f"1 {model_answers.HELD_OUT}, 0 {model_answers.KNOWN}"
    assert found["outcome"] == "NOT CHECKED"
    assert found["notes"] == [f"not checked: T7 compares no value: {wanted}"]
    # A file with a header only has no known outcome; a file with one row has.
    (tmp_path / "2025_after.csv").write_text("alert,at\n")
    (tmp_path / "2026_after.csv").write_text("alert,at\n7,1\n")
    found = model_answers.check(tmp_path / "answers", {"ember": "now"}, tmp_path, SPEC)
    assert found["outcome"] == "NOT CHECKED" and found["counts"][model_answers.KNOWN] == 1


def test_a_held_out_answer_is_of_an_alert_after_the_test_with_valid_answers(tmp_path):
    folder = tmp_path / "answers" / "2026"
    folder.mkdir(parents=True)
    # Made before its moment; the 24-hour answer of an alert that started on 1 September; an alert
    # that starts after the moment of its answer.
    answer(folder, "a", at("2026-10-30T10:00:00+00:00", "2026-09-01T10:00:00+00:00"), "now")
    started = "2026-09-01T12:00:00+00:00"
    answer(
        folder, "c", at("2026-09-02T12:00:00+00:00", "2026-09-02T12:01:00+00:00", started), "now"
    )
    started = "2026-10-31T10:00:00+00:00"
    answer(
        folder, "e", at("2026-10-30T10:00:00+00:00", "2026-10-30T10:01:00+00:00", started), "now"
    )
    # A part with no file of now; an answer that is not valid; an answer with the mark only.
    body = {"moment_at": "2026-10-30T10:00:00+00:00", "made_at": "2026-10-30T10:01:00+00:00"}
    body["first_available_at"] = body["moment_at"]
    (folder / "b.json").write_text(json.dumps(body | {"parts": {"other": {"rank": 0.5}}}))
    parts = {"ember": {"rank": 0.5, "model": "now"}, "size": 0.3, "reach": None}
    (folder / "d.json").write_text(json.dumps(body | {"parts": parts}))
    (folder / "f.json").write_text(json.dumps(body | {"parts": {"ember": {"model": "now"}}}))
    found = model_answers.check(tmp_path / "answers", {"ember": "now"}, tmp_path, SPEC)
    assert found["counts"]["made before its moment"] == 1
    assert found["counts"]["files with the start of the alert after the moment"] == 1
    assert found["counts"]["files with an answer that is not valid"] == 2
    assert found["counts"][model_answers.HELD_OUT] == 0
