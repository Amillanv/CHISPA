"""Tests of the check T6 of `chispa model-check`: the tables of the checks with Sentinel-2 images or
a person, counted again from their saved rows (`docs/method.md` 11.47). The saved rows are
synthetic, and the code of CHISPA makes the published tables from them: a unit test only."""

import argparse
import csv

import numpy as np
import pytest

from chispa import config
from chispa.evaluation.checks import advance, burn, curve, images, joined, pixels
from chispa.evaluation.report import write_tables
from chispa.trust.model_check import model_areas, model_recount
from chispa.trust.model_check.model_protocol import EXACT, FAIL, NOT_CHECKED, PASS

GROUPS = ("unmatched", "matched", "no fire")
LABELS = {"unmatched": "HIGH events, unmatched", "matched": "HIGH events, matched"}
LABELS["no fire"] = "boxes, no fire"
SEEN = "t3"  # A chip of an event that the person saw an opinion on (config.IMAGE_NOT_BLIND).
TABLES = {
    "burn_check": (["group", "dnbr_step", "min_ha"], ["events", "sample", "clear", "burned"]),
    "burn_rule": ([], ["reference_fires", "called_burned", "recall", "f1"]),
    "image_check_2": (["group"], ["sample", "burned", "not_burned", "no_answer", "burned_share"]),
    "burn_curve": (["group", "day"], ["answers", "burned", "hectares_median", "same_as_last_day"]),
    "burn_curve_check": (["group"], ["rule_boxes", "rule_rank_correlation", "monitor_same"]),
    "burn_curve_joined": (["group", "day"], ["joined_burned", "curve_burned_share"]),
    "burn_pixels": (["group"], ["rule_ha", "found_share", "rank_correlation", "ratio_median"]),
    "advance_check": ([], ["with_two_advances", "ratio_median", "turn_deg_median"]),
}


def section(years: tuple = (2023, 2024)) -> dict:
    """Return a section `recount` with the values of `config.py`."""
    dark, dark_ha = config.BURN_CANDIDATES[config.BURN_RULE]
    rules = {"min_clear": config.BURN_MIN_CLEAR, "dnbr_step": config.BURN_DNBR_MIN}
    rules |= {"min_ha": config.BURN_HA_MIN, "dnbr_steps": list(config.BURN_DNBR_STEPS)}
    rules["ha_steps"] = list(config.BURN_HA_STEPS)
    rules["parts"] = [
        ["HIGH events, unmatched", "unmatched", ["yes", "no"]],
        ["HIGH events, unmatched, no mapped fire in the box", "unmatched", ["no"]],
        ["HIGH events, matched", "matched", ["yes", "no"]],
        ["boxes, no fire", "no fire", ["yes", "no"]],
    ]
    rules |= {"labels": LABELS, "answers": list(images.ANSWERS), "seen": [SEEN]}
    rules |= {"curve_days": list(config.CURVE_DAYS), "curve_min_ha": dark_ha}
    rules["others"] = {
        "rule": {"key": dark, "min_ha": dark_ha, "clear": True},
        "monitor": {"key": "monitor", "min_ha": config.BURN_CANDIDATES["monitor"][1]},
    }
    rules["others"]["monitor"]["clear"] = False
    rules |= {"pixel_min_ha": config.BURN_HA_MIN, "advance_factor": config.ADVANCE_SAME_FACTOR}
    rules["advance_deg"] = config.ADVANCE_SAME_DEG
    tables = {
        name: {"years": list(years), "key": key, "columns": columns}
        for name, (key, columns) in TABLES.items()
    }
    found = {"years": list(years), "development_year": years[0], "rules": rules}
    return found | {"tables": tables, "not_checked": {"burn_curve_events": "rows not saved"}}


def write(path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def saved_rows(folder, seed: int) -> None:
    """Write the saved rows of one year, as the checks of the code save them."""
    random, ids = np.random.default_rng(seed), [f"t{at}" for at in range(60)]
    group = {one: GROUPS[at % 3] for at, one in enumerate(ids)}
    targets = [
        {"group": group[one], "events_in_group": "" if group[one] == "no fire" else "75"}
        | {"id": one, "map_in_box": "yes" if random.random() < 0.4 else "no"}
        for one in ids
    ]
    write(folder / "burn_check" / "targets.csv", targets)
    steps = {str(step): f"{random.gamma(1, 12):.2f}" for step in config.BURN_DNBR_STEPS}
    write(
        folder / "burn_check" / "measures.csv",
        [{"id": one, "clear_share": f"{random.random():.3f}"} | steps for one in ids],
    )
    texts = ["Burned", "Not burned", "Cannot tell", ""]
    key = [{"chip": f"c{at}", "id": one, "group": group[one]} for at, one in enumerate(ids)]
    write(folder / "image_check_2" / "key.csv", key)
    answers = [{"chip": row["chip"], "answer": str(random.choice(texts))} for row in key]
    write(folder / "image_check_2" / "answers.csv", [row | {"note": ""} for row in answers])
    days = [
        {"id": one, "day": day, "clear_share": f"{random.random():.3f}"}
        | {"burned_ha": f"{random.gamma(1, 2):.2f}" if random.random() < 0.6 else "0"}
        for one in ids
        for day in config.CURVE_DAYS
    ]
    write(folder / "burn_curve" / "days.csv", days)
    write(folder / "burn_curve" / "joined.csv", [row for row in days if row["day"] == 10])
    other = [
        {"id": one, "clear_share": f"{random.random():.3f}", "scenes": "2"}
        | {"0.3/0.2": f"{random.gamma(1, 2):.2f}", "monitor": f"{random.gamma(1, 3):.2f}"}
        for one in ids
    ]
    write(folder / "burn_candidates" / "measures.csv", other)
    areas = [
        {"id": one, "clear_ha": "50", "rule_ha": f"{random.gamma(1, 9):.2f}"}
        | {"map_ha": f"{random.gamma(1, 20):.2f}", "both_ha": f"{random.gamma(1, 4):.2f}"}
        for one in ids
    ]
    write(folder / "burn_pixels" / "areas.csv", areas)
    events = [
        {"id": one, "view_b": "x" if random.random() < 0.8 else ""}
        | {"viirs_advance_m": f"{random.gamma(2, 500):.1f}", "viirs_direction_deg": "40"}
        | {"ground_advance_m": "" if random.random() < 0.2 else f"{random.gamma(2, 500):.1f}"}
        | {"ground_direction_deg": f"{random.uniform(0, 360):.1f}"}
        for one in ids[:20]
    ]
    write(folder / "advance_check" / "events.csv", events)


def published(results, year: int, development: bool) -> None:
    """Make the published tables of a year from its saved rows with the code of CHISPA."""
    folder = results / str(year)
    targets = burn.read(folder / "burn_check" / "targets.csv")
    measures = burn.read(folder / "burn_check" / "measures.csv")
    days = burn.read(folder / "burn_curve" / "days.csv")
    answers = images.read_answers(folder / "image_check_2")
    answers = [row for row in answers if row[0] != SEEN]
    tables = {"burn_check": burn.table(targets, measures, development)}
    tables["burn_rule"] = burn.rule_table(targets, measures)
    tables["image_check_2"] = images.count(answers)
    tables["burn_curve"] = curve.table(targets, days)
    other = burn.read(folder / "burn_candidates" / "measures.csv")
    tables["burn_curve_check"] = curve.check_table(targets, days, other)
    tables["burn_curve_joined"] = joined.table(
        targets, burn.read(folder / "burn_curve" / "joined.csv"), days
    )
    tables["burn_pixels"] = pixels.table(targets, burn.read(folder / "burn_pixels" / "areas.csv"))
    tables["advance_check"] = advance.table(burn.read(folder / "advance_check" / "events.csv"))
    write_tables(tables, year, results)


@pytest.fixture
def results(tmp_path):
    for seed, year in enumerate((2023, 2024)):
        saved_rows(tmp_path / str(year), seed)
        published(tmp_path, year, year == 2023)
    return tmp_path


def test_the_recount_agrees_with_the_code(results):
    found = model_recount.check(results, section())
    for year in ("2023", "2024"):
        assert found[year]["outcome"] == PASS, found[year]["failures"]
        assert found[year]["agreement"] == EXACT
    # The development year has each pair of step and area: 12 pairs of 4 parts.
    assert len(found["2023"]["rows"]["burn_check"]) == 48
    assert len(found["2024"]["rows"]["burn_check"]) == 4
    assert found["all"]["outcome"] == NOT_CHECKED
    assert found["all"]["notes"] == ["not checked: burn_curve_events: rows not saved"]


def test_a_changed_answer_or_cell_fails(results):
    path = results / "2024" / "image_check_2" / "answers.csv"
    lines = path.read_text().splitlines()
    first = lines[1].split(",")
    first[1] = "Not burned" if first[1] != "Not burned" else "Burned"
    path.write_text("\n".join([lines[0], ",".join(first), *lines[2:]]) + "\n")
    found = model_recount.check(results, section())
    assert found["2024"]["outcome"] == FAIL
    assert all(text.startswith("image_check_2") for text in found["2024"]["failures"])
    assert found["2023"]["outcome"] == PASS
    table = results / "2023" / "advance_check.csv"
    lines = table.read_text().splitlines()
    cells = lines[1].split(",")
    cells[2] = str(int(cells[2]) + 1)  # with_two_advances
    table.write_text("\n".join([lines[0], ",".join(cells)]) + "\n")
    found = model_recount.check(results, section())
    assert found["2023"]["failures"] == [
        f"advance_check () with_two_advances: published {cells[2]}, second {int(cells[2]) - 1}"
    ]


def test_the_area_needs_the_folder(results):
    protocol = {"recount": section(), "years": {"fit": [2023]}}
    chosen = argparse.Namespace(recount=None)
    assert model_areas.recount_area({}, chosen) == {}
    assert model_areas.recount_area(protocol, chosen)["all"]["outcome"] == NOT_CHECKED
    chosen.recount = results
    report = {"tasks": {}, "results": {}, "severity": {}}
    report["recount"] = model_areas.recount_area(protocol, chosen)
    second = model_areas.second_cells(report, protocol | {"recount": section()})
    key = (("dnbr_step", "0.3"), ("group", "boxes, no fire"), ("min_ha", "10.0"))
    found = report["recount"]["2024"]["rows"]["burn_check"][3]
    assert second[("2024/burn_check.csv", key, "clear")] == found["clear"]
    keys = [one for one in second if one[0] == "2024/burn_check.csv" and one[2] == "clear"]
    assert len(keys) == 4
