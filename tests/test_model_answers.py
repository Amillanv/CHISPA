"""Tests of the check T7 of `chispa model-check`: the saved live answers, and their test time."""

import json

from chispa.trust.model_check import model_answers

SPEC = {"seen_until": "2026-09-02T00:00:00+00:00", "late_s": 3600}


def answer(folder, name: str, moment: str, made: str, mark: str | None, started=None) -> None:
    body = {"moment_at": moment, "made_at": made, "first_available_at": started or moment}
    body |= {"parts": {"ember": {"rank": 0.5, "model": mark}}} if mark else {"no_answer": "a part"}
    (folder / f"{name}.json").write_text(json.dumps(body))


def test_the_counts_of_the_saved_answers(tmp_path):
    folder = tmp_path / "answers" / "2026"
    folder.mkdir(parents=True)
    # On time and of the file of now; late and of an older file; before the time of the test; none.
    answer(folder, "a", "2026-10-30T10:00:00+00:00", "2026-10-30T10:01:00+00:00", "now")
    answer(folder, "b", "2026-10-30T10:00:00+00:00", "2026-11-29T22:00:00+00:00", "old")
    answer(folder, "c", "2026-08-30T10:00:00+00:00", "2026-08-30T10:00:30+00:00", "now")
    answer(folder, "d", "2026-10-30T10:00:00+00:00", "2026-10-30T10:01:00+00:00", None)
    found = model_answers.check(tmp_path / "answers", {"ember": "now"}, tmp_path, SPEC)
    assert found["counts"] == {
        "files with answers": 3,
        "files with no answer": 1,
        "made late": 1,
        "made before its moment": 0,
        "alerts that started after the time of the test": 2,
        "files with an answer that is not valid": 0,
        "ember: answers of the model file of now": 2,
        "ember: answers of an older file (old)": 1,
        "files of rows with a known outcome": 0,
        model_answers.HELD_OUT: 1,
    }
    # T7 counts and classifies. It compares no value: it is never a pass, also with known outcomes.
    wanted = f"1 {model_answers.HELD_OUT}, 0 files of rows with a known outcome"
    assert found["outcome"] == "NOT CHECKED"
    assert found["notes"] == [f"not checked: T7 compares no value: {wanted}"]
    (tmp_path / "2026_after.csv").write_text("alert,at\n")
    found = model_answers.check(tmp_path / "answers", {"ember": "now"}, tmp_path, SPEC)
    assert found["outcome"] == "NOT CHECKED"


def test_a_held_out_answer_is_of_an_alert_after_the_test_with_valid_answers(tmp_path):
    folder = tmp_path / "answers" / "2026"
    folder.mkdir(parents=True)
    # Made before its moment; a part with no file of now; the 24-hour answer of an alert that
    # started on 1 September; a file with an answer that is not valid.
    answer(folder, "a", "2026-10-30T10:00:00+00:00", "2026-09-01T10:00:00+00:00", "now")
    body = {"moment_at": "2026-10-30T10:00:00+00:00", "made_at": "2026-10-30T10:01:00+00:00"}
    body["first_available_at"] = body["moment_at"]
    (folder / "b.json").write_text(json.dumps(body | {"parts": {"other": {"rank": 0.5}}}))
    started = "2026-09-01T12:00:00+00:00"
    answer(folder, "c", "2026-09-02T12:00:00+00:00", "2026-09-02T12:01:00+00:00", "now", started)
    parts = {"ember": {"rank": 0.5, "model": "now"}, "size": 0.3, "reach": None}
    (folder / "d.json").write_text(json.dumps(body | {"parts": parts}))
    found = model_answers.check(tmp_path / "answers", {"ember": "now"}, tmp_path, SPEC)
    assert found["counts"]["made before its moment"] == 1
    assert found["counts"]["alerts that started after the time of the test"] == 3
    assert found["counts"]["files with an answer that is not valid"] == 1
    assert found["counts"][model_answers.HELD_OUT] == 0
