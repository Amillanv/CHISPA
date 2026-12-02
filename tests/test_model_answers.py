"""Tests of the check T7 of `chispa model-check`: the saved live answers, and their test time."""

import json

from chispa.trust.model_check import model_answers

SPEC = {"seen_until": "2026-09-02T00:00:00+00:00", "late_s": 3600}


def answer(folder, name: str, moment: str, made: str, mark: str | None) -> None:
    body = {"moment_at": moment, "made_at": made}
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
        "after the time of the test": 2,
        "ember: answers of the model file of now": 2,
        "ember: answers of an older file (old)": 1,
        "files of rows with a known outcome": 0,
    }
    assert found["outcome"] == "PASS"
