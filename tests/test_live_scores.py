"""Tests of the scores of the saved live answers, with cases small enough for paper."""

import csv
import json
from datetime import UTC, datetime, timedelta

import pytest

from chispa import parts
from chispa.answers import alert_answers
from chispa.evaluation import live_scores
from chispa.fusion.store import to_text
from chispa.inputs import pool
from chispa.parts import confidence, reach, size

T0 = datetime(2026, 11, 1, 12, tzinfo=UTC)
# The saved part of now: its mark, and the base rate of the fit of each model.
SAVED = {"mark": "m1", "models": {"0": {"base_rate": 0.25}}}


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    monkeypatch.setattr("chispa.config.ANSWERS_LATE", timedelta(hours=1))
    monkeypatch.setattr("chispa.config.EVAL_MIN_FIRE_HA", 10.0)


def pair(number: int, size_ha: float, found: dict | None, late_h: float = 0.5) -> tuple[dict, dict]:
    """A row of the pool with its outcome, and the saved answer of its alert at 30 minutes. The
    first detection of each alert came `number` minutes after T0: that names the alert. The
    confidence gave `found`, and the answer was complete `late_h` hours after its moment."""
    first = (int((T0 + timedelta(minutes=number)).timestamp()), int(T0.timestamp()), -17.5, -57.5)
    answer = alert_answers.head(number, "0", first)
    made = datetime.fromisoformat(answer["moment_at"]) + timedelta(hours=late_h)
    answer |= {"made_at": to_text(made), "parts": {"confidence": found}}
    row = {"moment_h": "0", "first_available": first[0], "first_observed": first[1]}
    row |= {"first_lat": first[2], "first_lon": first[3], "size_ha": size_ha}
    return row | {"near_earlier": False, "level": 1, "detections_log": 0.0}, answer


def gave(chance: float | None, rank: float, mark: str = "m1") -> dict:
    return {"chance": chance, "rank": rank, "model": mark}


def test_answer_joins_the_row_of_its_first_detection_and_moment():
    row, answer = pair(1, 50.0, None)
    other, _ = pair(2, 0.0, None)
    found = live_scores.joined([answer], [row, other])
    assert [(one["size_ha"], one["answer"]) for one in found] == [(50.0, answer)]
    # The same alert at its second moment is a different answer: it has no row here.
    assert live_scores.joined([answer | {"moment_h": "24"}], [row, other]) == []


def test_answer_is_late_after_the_limit():
    assert not live_scores.late(pair(1, 0.0, None, late_h=1.0)[1])
    assert live_scores.late(pair(1, 0.0, None, late_h=1.01)[1])


def test_each_part_reads_the_values_of_one_model_in_its_saved_answer():
    assert confidence.saved_values({"chance": None, "rank": 0.7}, "0") == {"a rank": 0.7}
    limits = [{"limit_ha": 100.0, "chance_if_fire": None, "rank_if_fire": 0.3}]
    limits += [{"limit_ha": 1000.0, "chance_if_fire": 0.1, "rank_if_fire": 0.6}]
    found = size.saved_values({"limits": limits}, ("0", 1000.0))
    assert found == {"a percentage": 0.1, "a rank": 0.6}
    hours = [{"hours": 12, "rank_if_fire": None, "no_rank": "the distance alone does as well"}]
    hours += [{"hours": 24, "rank_if_fire": 0.8, "no_rank": None}]
    found = {"groups": [{"group": "buildings", "hours": hours}]}
    assert reach.saved_values(found, ("buildings", 12)) == {}
    assert reach.saved_values(found, ("buildings", 24)) == {"a rank": 0.8}


def test_saved_values_are_scored_against_what_came_with_the_late_answers_apart():
    # Four answers in time. They expect 1.0 alert with a new fire, and 1 came. The constant
    # 0.25 has a mean square error of 0.1875, and the chances one of (0.36 + 3 * 0.04) / 4 = 0.12.
    came = ((50.0, 0.4), (0.0, 0.2), (0.0, 0.2), (0.0, 0.2))
    pairs = [pair(n, size_ha, gave(chance, chance)) for n, (size_ha, chance) in enumerate(came)]
    pairs.append(pair(10, 50.0, gave(None, 0.9)))  # Only GOES rows of INPE: a rank, no chance.
    pairs.append(pair(11, 50.0, gave(None, 0.9)))  # Near an earlier alert: not in the question.
    pairs[-1][0]["near_earlier"] = True
    pairs.append(pair(12, 50.0, gave(0.5, 0.5), late_h=3))  # Made 3 hours after its moment.
    pairs.append(pair(13, 0.0, gave(0.5, 0.5, "m0")))  # From the saved part of before.
    pairs.append(pair(14, 0.0, {"no_answer": "no saved part"}))
    rows = live_scores.joined([answer for _, answer in pairs], [row for row, _ in pairs])
    table = live_scores.model_rows(confidence, "0", rows, SAVED)
    of = {(row["role"], row["mark"], row["value"]): row for row in table}
    found = of[live_scores.LIVE, "m1", "percentage"]
    assert (found["rows"], found["yes"], found["auc"]) == (4, 1, 1.0)
    assert (found["expected"], found["observed_to_expected"]) == (1.0, 1.0)
    assert found["brier_skill"] == round(1 - 0.12 / 0.1875, 4)
    # The rank has the alert with no chance also: 5 answers, and 2 with a new fire first.
    found = of[live_scores.LIVE, "m1", "rank"]
    assert (found["rows"], found["yes"], found["auc"], found["expected"]) == (5, 2, 1.0, None)
    # Each alert has the same level: that baseline puts no alert first.
    assert of[live_scores.LIVE, "m1", "level of the fusion"]["auc"] == 0.5
    found = of[live_scores.LATE, "m1", "percentage"]
    assert (found["rows"], found["yes"], found["auc"]) == (1, 1, None)
    # The base rate of the fit of the saved part of before is not known: no Brier skill score.
    found = of[live_scores.LIVE, "m0", "percentage"]
    assert (found["rows"], found["yes"], found["brier_skill"]) == (1, 0, None)
    # Three groups, each with its chances, its ranks and the two baselines.
    assert len(table) == 12


def files_of(tmp_path, pairs: list[tuple[dict, dict]], monkeypatch) -> tuple:
    """Put some answers in the folder of 2026, and return the three folders of a run."""
    monkeypatch.setattr(parts, "PARTS", (confidence,))
    monkeypatch.setattr(alert_answers, "load_parts", lambda: {"confidence": SAVED})
    folder = tmp_path / "answers" / "2026"
    folder.mkdir(parents=True)
    for number, (_, answer) in enumerate(pairs):
        (folder / f"{number}.json").write_text(json.dumps(answer))
    (folder / "none.json").write_text(json.dumps({"no_answer": "no weather of the day"}))
    return tmp_path / "answers", tmp_path / "pool", tmp_path / "results"


def test_year_with_no_known_outcome_has_no_table(tmp_path, monkeypatch):
    folders = files_of(tmp_path, [pair(1, 0.0, gave(0.2, 0.2), late_h=3)], monkeypatch)
    text = live_scores.run(*folders)
    assert text == "2026: 1 answers with a row, 1 of them late, and 0 with a known outcome."
    assert not (folders[2] / "2026" / "scores_live.csv").exists()


def test_table_of_a_year_has_the_answers_whose_outcome_is_in_the_pool(tmp_path, monkeypatch):
    pairs = [pair(1, 50.0, gave(0.4, 0.4)), pair(2, 0.0, gave(0.2, 0.2))]
    folders = files_of(tmp_path, pairs, monkeypatch)
    pool.write([pairs[0][0]], folders[1] / "2026_after.csv")  # The map has one outcome now.
    text = live_scores.run(*folders)
    assert text == "2026: 2 answers with a row, 0 of them late, and 1 with a known outcome."
    with (folders[2] / "2026" / "scores_live.csv").open(newline="") as file:
        table = list(csv.DictReader(file))
    assert [(row["year"], row["value"], row["rows"], row["yes"]) for row in table] == [
        ("2026", "percentage", "1", "1"),
        ("2026", "rank", "1", "1"),
        ("2026", "level of the fusion", "1", "1"),
        ("2026", "number of detections", "1", "1"),
    ]


def test_score_needs_the_saved_part_of_now(tmp_path, monkeypatch):
    folders = files_of(tmp_path, [], monkeypatch)
    monkeypatch.setattr(alert_answers, "load_parts", lambda: {"confidence": None})
    with pytest.raises(RuntimeError, match="Run `chispa fit` first"):
        live_scores.run(*folders)
