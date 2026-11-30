"""The evaluation: compare detections, alerts and the answers of the parts with what came.

The modules at the top of this folder are fixed, and they import no module of its two folders.
The fusion against the mapped fires: `match.py` (which detection belongs to which fire),
`recall.py` (which fires does a configuration find, and when), `events.py` (is one event one
fire, and what does a level mean), `inputs.py` and `run.py`. The outcomes: `monitor_fires.py`
(the fires of a year from the Monitor map), `fronts.py` (where each front went) and
`front_alerts.py` (the alerts that got a front). The parts: `pool_rows.py` makes the rows of
the pool with their outcomes, `scores.py` makes the one table of scores, and `live_scores.py`
scores the saved answers. `report.py` writes each table.
`checks/` has the checks of the stages, and `forecast/` has the tables of the growth forecast.
The fusion, the inputs, the parts and the answers never import this package.
"""
