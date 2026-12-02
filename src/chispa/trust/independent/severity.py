"""A second implementation of the points of the severity, from the words of `docs/method.md`
11.14 and the rules of an approved protocol. It imports no CHISPA code.

The readings of the method, frozen in the section `severity` of the protocol:

- A value gets an equal part of the points of its part for each step that it reaches: the value
  is the step or larger. No value gives no points.
- The land cover gives the points of its group. An alert with no group gets none.
- Protected or indigenous land: all points if the nearer of the two areas is at 0 km, the near
  points if it is not farther than the near distance, and no points if it is farther.
- The severity is the sum of the points, in the sequence of the parts of the protocol.
"""


def points(facts: dict, rules: dict) -> dict[str, float]:
    """Return the points of each part of one alert, in the sequence of the parts."""
    found = {}
    for part in rules["parts"]:
        if part == "cover":
            group = facts["cover"]
            found[part] = 0.0 if group is None else float(rules["cover"].get(group, 0))
        elif part == "land":
            found[part] = _land(facts, rules["land"])
        else:
            rule = rules["steps"][part]
            value = facts[rule["fact"]]
            reached = 0 if value is None else sum(1 for step in rule["steps"] if value >= step)
            found[part] = rule["points"] * reached / len(rule["steps"])
    return found


def _land(facts: dict, rule: dict) -> float:
    nearest = min(facts[name] for name in rule["facts"])
    if nearest == 0:
        return float(rule["inside"])
    return float(rule["near"]) if nearest <= rule["near_km"] else 0.0
