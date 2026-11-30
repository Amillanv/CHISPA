"""The parts of an alert that have a model: each part answers one question.

A question has the form of `docs/method.md` section 7.4: for a unit at a moment, with the inputs
that we had then, what is the chance of an outcome, if a condition is true? A module of this
folder has one part: its question (the condition, the names of its inputs, the outcome), its fit
from the rows of the pool, and its answer for one row. A part reads rows only (the folder
`inputs/` makes them): it reads no store, no source and no value of a different part.
`fit.py` has what the parts share: the kinds of model and the file of a fitted part.
`severity.py` is a heuristic with fixed rules: it has no fit, and it reads the facts of a row.
"""

from chispa.parts import confidence, front_chance, reach, size

# The parts of an alert that have a fit, in the sequence of the answer file and of the table of
# scores. A new part goes into this list only: the answers and the scores read it.
PARTS = (confidence, size, front_chance, reach)
