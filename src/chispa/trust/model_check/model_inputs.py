"""The check T2: the inputs of pool rows again, with their time rules (`docs/method.md` 11.47).

The section `inputs` of the protocol gives the seed, the rows of each year, the kinds of the
targeted rows and the time rules. For each chosen row, `model_inputs_data.py` reads the event of
the alert at the moment from a copy of the store, the maps of the years of the rules and the days
of the weather, and `independent/inputs.py` makes each input again. Each input must agree with the
pool in the tolerance. The fusion is that of the store (Phase 3 checked it). The static inputs and
`has_advance` get a range check only: a limit. It reads files only.
"""

from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from chispa.trust.model_check import model_rows
from chispa.trust.model_check.model_case import not_checked, result
from chispa.trust.model_check.model_inputs_data import Sources
from chispa.trust.model_check.model_protocol import EXACT, NUMERICAL

EXAMPLES = 3  # The rows that a failure of one input gives as examples.


def check(store: Path, pool_dir: Path, spec: dict) -> dict:
    """Return the outcome of each year of the section `inputs` of the protocol."""
    pool, _ = model_rows.read_pool(pool_dir, spec["years"])
    sources = Sources(store, spec)
    chosen = {year: choose(pool, year, spec) for year in spec["years"]}
    # The merges go forward in time: the rows of all years in the sequence of their moments.
    order = sorted((pool["at"][at], year, at) for year, rows in chosen.items() for at in rows)
    found = {year: [] for year in spec["years"]}
    for _, year, at in order:
        found[year].append((at, sources.second(_row(pool, at))))
    return {str(year): year_outcome(pool, rows, chosen[year], spec) for year, rows in found.items()}


def _row(pool: dict, at: int) -> dict:
    return {name: values[at] for name, values in pool.items()}


def choose(pool: dict, year: int, spec: dict) -> dict[int, str]:
    """Return the chosen rows of a year: a seeded random sample, and some rows of each targeted
    kind (a time boundary of a rule, or a missing value). Each row has the reason of its choice."""
    of_year = np.flatnonzero(pool["year"] == year)
    keys = model_rows.keys(pool, pool["year"] == year, ["year", "alert", "moment_h"])
    sequence = sorted(range(len(keys)), key=lambda at: model_rows.order(keys[at]))
    of_year = of_year[sequence]
    random = np.random.default_rng([spec["seed"], year])
    count = min(spec["rows"], len(of_year))
    found = {int(at): "sample" for at in random.choice(of_year, count, replace=False)}
    for number, (kind, mask) in enumerate(targeted(pool, year, spec).items()):
        rows = of_year[mask[of_year]]
        some = np.random.default_rng([spec["seed"], year, number])
        for at in some.choice(rows, min(spec["targeted"], len(rows)), replace=False):
            found.setdefault(int(at), kind)
    return found


def targeted(pool: dict, year: int, spec: dict) -> dict[str, np.ndarray]:
    """Return, for each kind of targeted row, True for the rows of that kind."""
    at = pool["at"]
    days = [datetime.fromtimestamp(float(one), UTC) for one in at]
    near_july = np.array([(day.month, day.day) in ((6, 30), (7, 1)) for day in days])
    near_year = np.array([(day.month, day.day) in ((12, 31), (1, 1)) for day in days])
    covers = [f"on_{name}" for name in spec["cover"]["covers"]]
    return {
        "first hours of a UTC day": at % 86_400 < spec["day_start_s"],
        "a map year changes": near_july | near_year,
        "no fire power": pool["no_power"] == 1,
        "an advance": pool["has_advance"] == 1,
        "no land cover group": np.all([pool[name] == 0 for name in covers], axis=0),
        "a moment in the next year": at >= datetime(year + 1, 1, 1, tzinfo=UTC).timestamp(),
    }


def year_outcome(pool: dict, rows: list[tuple[int, dict]], chosen: dict, spec: dict) -> dict:
    """Return the outcome of the rows of one year: each second input against the pool."""
    if not rows:
        return not_checked("not checked: the pool has no row of this year")
    wrong, largest, compared, skipped, failed = {}, 0.0, 0, [], []
    for at, (kind, second) in rows:
        if kind != "values":
            (skipped if kind == "skip" else failed).append(
                f"row {int(pool['alert'][at])}: {second}"
            )
            continue
        for name, value in second.items():
            own, compared = float(pool[name][at]), compared + 1
            if abs(own - value) <= spec["tolerance"]:
                largest = max(largest, abs(own - value))
            else:
                text = f"{chosen[at]} row {int(pool['alert'][at])}/{pool['moment_h'][at]:g}"
                wrong.setdefault(name, []).append(f"{text}: pool {own}, second {value}")
    failures = [
        f"{name}: {len(found)} rows differ: {'; '.join(found[:EXAMPLES])}"
        for name, found in sorted(wrong.items())
    ]
    failures += failed + static_failures(pool, [at for at, _ in rows], spec)
    kinds = {kind: list(chosen.values()).count(kind) for kind in sorted(set(chosen.values()))}
    notes = [f"{len(rows)} rows ({kinds}): {compared} values compared"]
    notes.append(f"the largest difference of a value that agrees: {largest}")
    notes += [f"not checked: {text}" for text in skipped]
    notes.append(f"a range check only: {', '.join(spec['static'])}")
    return result(failures, notes, EXACT if largest == 0 else NUMERICAL)


def static_failures(pool: dict, rows: list[int], spec: dict) -> list[str]:
    """Return a failure for each static input of a chosen row that is not a finite number of 0
    or more, and for `has_advance` that is not 0 or 1."""
    failures = []
    for name in spec["static"]:
        values = pool[name][rows]
        bad = ~np.isfinite(values) | (values < 0)
        if name == "has_advance":
            bad |= ~np.isin(values, (0.0, 1.0))
        if bad.any():
            failures.append(f"{name}: {int(bad.sum())} chosen rows have a value out of range")
    return failures
