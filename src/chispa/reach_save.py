"""Save what a live alert needs for its chance to come to an asset: the trees and the ranks.

`reach_live.py` gives an alert of today its facts and its ranks from one file. This module makes
the file: for each group with a rank, the trees of each number of hours, fitted on the alerts
with a mapped fire of each year with an annual map, and the values of those alerts that give a
rank: the chance if the alert is a fire (section 11.37). The trees learn from the rows of
the evaluation (`evaluation/reach_rows.py`): an alert of a recorded year with its answer from the
map. Thus this module imports the evaluation, and `reach_live.py` gets it as a function and does
not. `chispa update` runs it when the file is absent or of other settings: some minutes.
`docs/method.md` section 11.38 gives the rules.
"""

from datetime import datetime
from pathlib import Path

import numpy as np

from chispa import config, reach
from chispa.evaluation.confidence import as_table
from chispa.evaluation.reach_chance import place_names
from chispa.evaluation.reach_rows import reach_rows
from chispa.forecast_model import fit_trees
from chispa.risk import DIGITS
from chispa.store import to_text


def refresh(store_path: Path, raw_dir: Path, now: datetime) -> str:
    """Make the saved trees from the alerts of each year with an annual map, and return a note."""
    years = sorted(config.YEAR_ROLES)
    rows = [row for year in years for row in reach_rows(year, store_path, raw_dir)]
    reach.save_models({"made_at": to_text(now), "fit_years": years} | fit(rows))
    return f"New saved trees of the chance to come to an asset: {years[0]} to {years[-1]}."


def fit(rows: list[dict]) -> dict[str, dict]:
    """Return, for each group with a rank, its input names, the trees of each number of hours,
    and the values of the training rows in sequence: a new value gets its rank from them.

    The trees learn from the rows with a mapped fire that are not at the group (rules 3 and 5).
    """
    found: dict[str, dict] = {"names": {}, "trees": {}, "reference": {}}
    for group in config.REACH_RANK_GROUPS:
        learn = [row for row in rows if row["size_ha"] > 0 and not row["at_group"][group]]
        names = place_names(group)
        table, _ = as_table(learn, names)
        hours = np.array([row["hours"][group] for row in learn])
        years = np.array([row["year"] for row in learn])
        trees = {
            limit: fit_trees(table, (hours <= limit) * 1.0, years) for limit in config.REACH_HOURS
        }
        values = reach.tree_values(trees, table)
        found["names"][group], found["trees"][group] = names, trees
        found["reference"][group] = {
            limit: np.sort(value.round(DIGITS)) for limit, value in values.items()
        }
    return found
