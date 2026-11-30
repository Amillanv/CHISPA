"""The row of each unit at a moment: the layer between the record and the models.

A model asks a question of the form of `docs/method.md` section 7.4: for a unit at a moment,
with the inputs that we had then, what is the chance of an outcome? The modules of this folder
make the row of a unit from the store and from the raw files: its facts, its marks and its
inputs. One function makes the row of a recorded alert for the pool and the row of an alert of
now. The modules import no model and no module of the evaluation: a model imports them.
`pool.py` is the file of the rows of one year, which each part reads.
"""
