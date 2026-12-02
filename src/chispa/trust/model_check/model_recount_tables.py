"""The second count of the tables of the checks with Sentinel-2 images or a person (T6,
`docs/method.md` 11.10, 11.17, 11.19 and 11.20).

The code saved the rows of each unit beside each table in results/<year>/<table>/: the targets of
the burn check, the measures of each box, the answers of the person, the days of the burn curve,
the areas of the pixels and the advances of the events. These functions count each published
column again from those rows, with the rules of the section `recount` of the protocol. They measure
no image again: the measures and the answers are reproduction only. A median is that of the
`statistics` module, and a share has 4 decimals: the readings of the code.
"""

import statistics

from chispa.trust.independent import scores
from chispa.trust.model_check.model_results import share


def burned(row: dict, column: str, min_ha: float, clear: float | None) -> bool | None:
    """Return the answer of a rule for one box: None with a view that is not clear enough (if the
    rule needs a clear view), else True if the hectares of the column are the minimum or more."""
    if clear is not None and float(row["clear_share"] or 0) < clear:
        return None
    return float(row[column] or 0) >= min_ha


def burn_rows(targets: list[dict], measures: list[dict], rules: dict, every: bool) -> list[dict]:
    """Return the rows of `burn_check`: for each part of the targets, the boxes with a clear view
    and those that the rule calls burned. `every` gives each pair of step and area."""
    by_id, chosen = {row["id"]: row for row in measures}, (rules["dnbr_step"], rules["min_ha"])
    pairs = [(s, h) for s in rules["dnbr_steps"] for h in rules["ha_steps"]] if every else [chosen]
    found = []
    for step, min_ha in pairs:
        for label, group, in_box in rules["parts"]:
            own = [t for t in targets if t["group"] == group and t["map_in_box"] in in_box]
            answers = [burned(by_id[t["id"]], str(step), min_ha, rules["min_clear"]) for t in own]
            clear, yes = sum(one is not None for one in answers), answers.count(True)
            row = {"group": label, "dnbr_step": step, "min_ha": min_ha, "sample": len(own)}
            row |= {"clear": clear, "burned": yes, "burned_share": share(yes, clear, 4)}
            row["events"] = own[0]["events_in_group"] if own and len(in_box) == 2 else ""
            row["chosen"] = "yes" if (step, min_ha) == chosen else ""
            found.append(row)
    return found


def rule_rows(targets: list[dict], measures: list[dict], rules: dict) -> list[dict]:
    """Return the row of `burn_rule`: the chosen rule on the matched events and the boxes with no
    fire."""
    by_id, counts = {row["id"]: row for row in measures}, {}
    for group in ("matched", "no fire"):
        answers = [
            burned(by_id[t["id"]], str(rules["dnbr_step"]), rules["min_ha"], rules["min_clear"])
            for t in targets
            if t["group"] == group
        ]
        counts[group] = (answers.count(True), sum(one is not None for one in answers))
    (found, fires), (false, boxes) = counts["matched"], counts["no fire"]
    row = {"reference_fires": fires, "called_burned": found, "recall": share(found, fires, 4)}
    row |= {"reference_boxes_no_fire": boxes, "boxes_called_burned": false}
    row |= {"false_share": share(false, boxes, 4), "precision": share(found, found + false, 4)}
    return [row | {"f1": share(2 * found, 2 * found + false + fires - found, 4)}]


def image_rows(key: list[dict], answers: list[dict], rules: dict) -> list[dict]:
    """Return the rows of `image_check_2`: the answers of the person for each group, with no
    chip of an event that the person saw an opinion on before the look."""
    given = {row["chip"]: row["answer"].strip().lower() for row in answers}
    units = [(row["group"], given[row["chip"]]) for row in key if row["id"] not in rules["seen"]]
    found = []
    for group, label in rules["labels"].items():
        own = [answer for of_group, answer in units if of_group == group]
        if not own:
            continue
        yes, no = own.count("burned"), own.count("not burned")
        row = {"group": label, "sample": len(own), "burned": yes, "not_burned": no}
        row |= {"cannot_tell": own.count("cannot tell")}
        row["no_answer"] = sum(answer not in rules["answers"] for answer in own)
        found.append(row | {"burned_share": share(yes, yes + no, 4)})
    return found


def curve(row: dict, rules: dict) -> bool | None:
    """Return the answer of the burn curve for one box at one day (the dark rule)."""
    return burned(row, "burned_ha", rules["curve_min_ha"], rules["min_clear"])


def curve_rows(targets: list[dict], days: list[dict], rules: dict) -> list[dict]:
    """Return the rows of `burn_curve`: for each group and day, the boxes with an answer, those
    that burned, and the boxes with the same answer as at the last day."""
    group_of = {t["id"]: t["group"] for t in targets}
    days = [row for row in days if row["id"] in group_of]
    last_day = max(rules["curve_days"])
    last = {row["id"]: curve(row, rules) for row in days if int(row["day"]) == last_day}
    found = []
    for group in (name for name in rules["labels"] if name in group_of.values()):
        for day in rules["curve_days"]:
            own = [r for r in days if group_of[r["id"]] == group and int(r["day"]) == day]
            answers = [curve(row, rules) for row in own]
            hectares = [float(r["burned_ha"]) for r, a in zip(own, answers, strict=True) if a]
            clear = sum(one is not None for one in answers)
            pairs = [(a, last.get(r["id"])) for r, a in zip(own, answers, strict=True)]
            pairs = [pair for pair in pairs if None not in pair]
            row = {"group": rules["labels"][group], "day": day, "boxes": len(own)}
            row |= {"answers": clear, "answer_share": share(clear, len(own), 4)}
            row |= {"burned": len(hectares), "burned_share": share(len(hectares), clear, 4)}
            row["hectares_median"] = round(statistics.median(hectares), 2) if hectares else None
            row |= {"with_last_day": len(pairs), "same_as_last_day": sum(a == b for a, b in pairs)}
            found.append(row)
    return found


def check_rows(targets: list[dict], days: list[dict], measures: list[dict], rules: dict) -> list:
    """Return the rows of `burn_curve_check`: the curve at its last day against the chosen rule and
    the Monitor map, on the boxes where both have an answer."""
    last = {row["id"]: row for row in days if int(row["day"]) == max(rules["curve_days"])}
    by_id, found = {row["id"]: row for row in measures}, []
    for group, label in rules["labels"].items():
        row = {"group": label}
        ids = [t["id"] for t in targets if t["group"] == group and t["id"] in last]
        for name, other in rules["others"].items():
            clear = rules["min_clear"] if other["clear"] else None
            pairs = [
                (curve(last[i], rules), burned(by_id[i], other["key"], other["min_ha"], clear), i)
                for i in ids
            ]
            pairs = [pair for pair in pairs if None not in pair[:2]]
            same = sum(one == two for one, two, _ in pairs)
            first = [float(last[i]["burned_ha"] or 0) for *_, i in pairs]
            second = [float(by_id[i][other["key"]] or 0) for *_, i in pairs]
            rank = scores.rank_correlation(first, second) if pairs else None
            row |= {f"{name}_boxes": len(pairs), f"{name}_same": same}
            row[f"{name}_same_share"] = share(same, len(pairs), 4)
            row[f"{name}_rank_correlation"] = None if rank is None else round(rank, 4)
        found.append(row)
    return found


def joined_rows(targets: list[dict], joined: list[dict], days: list[dict], rules: dict) -> list:
    """Return the rows of `burn_curve_joined`: the joined definition and the curve at the last
    day, for each group."""
    last = max(rules["curve_days"])
    by_id = {
        "joined": {row["id"]: row for row in joined},
        "curve": {row["id"]: row for row in days if int(row["day"]) == last},
    }
    found = []
    for group in (name for name in rules["labels"] if name in {t["group"] for t in targets}):
        ids = [t["id"] for t in targets if t["group"] == group]
        row = {"group": rules["labels"][group], "day": last, "boxes": len(ids)}
        for name, rows in by_id.items():
            answers = [curve(rows[i], rules) for i in ids if i in rows]
            clear, yes = sum(one is not None for one in answers), answers.count(True)
            row |= {f"{name}_answers": clear, f"{name}_burned": yes}
            row[f"{name}_burned_share"] = share(yes, clear, 4)
        found.append(row)
    return found


def pixel_rows(targets: list[dict], areas: list[dict], rules: dict) -> list[dict]:
    """Return the rows of `burn_pixels`: the hectares of the rule and of the map in each group,
    their agreement, and the ratio of the boxes with the minimum map area or more."""
    by_id, found = {row["id"]: row for row in areas if row["clear_ha"] != ""}, []
    for group in (name for name in rules["labels"] if name in {t["group"] for t in targets}):
        own = [by_id[t["id"]] for t in targets if t["group"] == group and t["id"] in by_id]
        rule, mapped, both = ([float(r[n]) for r in own] for n in ("rule_ha", "map_ha", "both_ha"))
        ratios = [r / m for r, m in zip(rule, mapped, strict=True) if m >= rules["pixel_min_ha"]]
        rank = scores.rank_correlation(rule, mapped) if own else None
        row = {"group": rules["labels"][group], "boxes": len(own), "rule_ha": round(sum(rule))}
        row |= {"map_ha": round(sum(mapped)), "both_ha": round(sum(both))}
        row |= {"found_share": share(sum(both), sum(mapped), 4)}
        row |= {"in_map_share": share(sum(both), sum(rule), 4), "boxes_with_map": len(ratios)}
        row["rank_correlation"] = None if rank is None else round(rank, 4)
        row["ratio_median"] = round(statistics.median(ratios), 4) if ratios else None
        found.append(row)
    return found


def advance_rows(events: list[dict], rules: dict) -> list[dict]:
    """Return the row of `advance_check`: the events with the two advances and the two
    directions, and how many agree in the factor and the angle of the protocol."""
    both = [row for row in events if row["viirs_advance_m"] and row["ground_advance_m"]]
    pairs = [(float(row["viirs_advance_m"]), float(row["ground_advance_m"])) for row in both]
    ratios = [viirs / ground for viirs, ground in pairs if ground > 0]
    factor = rules["advance_factor"]
    near = sum(1 / factor <= ratio <= factor for ratio in ratios)
    turns = [
        _turn(float(row["viirs_direction_deg"]), float(row["ground_direction_deg"]))
        for row in both
        if row["viirs_direction_deg"]
    ]
    same = sum(angle <= rules["advance_deg"] for angle in turns)
    row = {"events": len(events), "with_two_views": sum(row["view_b"] != "" for row in events)}
    row |= {"with_two_advances": len(ratios), "same_advance": near}
    for name, at in (("viirs_advance_m_median", 0), ("ground_advance_m_median", 1)):
        row[name] = round(statistics.median(pair[at] for pair in pairs)) if pairs else None
    row["ratio_median"] = round(statistics.median(ratios), 4) if ratios else None
    row |= {"same_advance_share": share(near, len(ratios), 4), "with_two_directions": len(turns)}
    row["turn_deg_median"] = round(statistics.median(turns), 1) if turns else None
    return [row | {"same_direction": same, "same_direction_share": share(same, len(turns), 4)}]


def _turn(first: float, second: float) -> float:
    """Return the angle between two directions, from 0 to 180 degrees."""
    angle = abs(first - second) % 360
    return min(angle, 360 - angle)
