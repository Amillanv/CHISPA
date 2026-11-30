"""The parts of an alert: each part answers one question, and each is one module of this folder.

A question has the form of `docs/method.md` section 7.4: for a unit at a moment, with the inputs
that we had then, what is the chance of an outcome, if a condition is true? A part reads rows
only (the folder `inputs/` makes them): it reads no store, no source and no value of a
different part. `fit.py` has what the parts share: the kinds of model and the file of a part.

A new part is a module of this folder and one name in the list `PARTS`. No other file changes:
the answer file, the table of scores, the scores of the saved answers and the event record read
the list. A part has these names:

- `NAME`, `CONDITION`, `OUTCOME`: its name and the two texts of its question.
- `CONFIG`: the names of the values of `config.py` that it reads. `question()`: its question as
  data, with those values. The mark of its saved file comes from the question.
- `keys()`: its models, for example one for each moment. `name_of(key)` and `label(key)`: the
  name of a model in the saved file and in a table.
- `asked(rows, key)`: the rows of the pool that the question is for. `outcomes(rows, key)`: 1
  for each row with the outcome. `baselines(key)`: the values that the model must put in a
  better sequence.
- `fit(rows)`: the fitted part. `values(fitted, rows, key)`: the value of a model for each row.
- `answer(fitted, row, older)`: its answer for the row of one alert of now, or None if the
  question is not for that row. `saved_values(found, key)`: the chance and the rank in a saved
  answer.
- `FIELD` and `record(saved, event)`: its field of the event record, and the value of that
  field from the saved answers of an event.

A part can also have these names. The engine has a default for each of them:

- `TREES = True`: its saved file is a pickle file.
- `past(fitted, rows)`: what its answer reads from the older alerts with a known outcome. The
  answer gets it as `older`.
- `asked_live(rows, key)`: the rows that a live alert can be, if they are not those of `asked`.
- `live_values(rows_of, fitted, key)` and `LIVE_VALUE`: the values that a live alert gets, if
  they are not the values of the model, and the name of the value that gives the kind of the
  answer.
- `COLUMNS` and `columns(rows, key)`: its own columns of the table of scores.
- `kind(of, one)`: its own rule for the kind of its answer: a percentage, a rank, or why none.

`severity.py` is a heuristic with fixed rules, in the list `RULES`: it has no fit, and it reads
the facts of a row. `forecast.py` is the one part of the unit "front": it has its own step in
`answers/` and its own tables in `evaluation/forecast/`.

The gate: the event record gives the answer of a part only if its name is in
`config.ALERT_PARTS`. A new part is not there. Its answers are saved and scored first.
"""

from chispa.parts import confidence, forecast, front_chance, reach, severity, size

# The parts of an alert that have a fit, in the sequence of the answer file and of the table of
# scores. A new part goes into this list only: the answers, the scores and the record read it.
PARTS = (confidence, size, front_chance, reach)
# The parts with fixed rules and no fit: the answer file has their answer for each row.
RULES = (severity,)


def names() -> tuple[str, ...]:
    """Return the name of each part: those of the two lists, and the growth forecast. The gate
    of an alert (`config.ALERT_PARTS`) has some of these names."""
    return (*(part.NAME for part in (*PARTS, *RULES)), forecast.NAME)
