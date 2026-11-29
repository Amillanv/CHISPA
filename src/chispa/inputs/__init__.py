"""The inputs of each unit at a moment: the layer between the sources and the models.

A model asks a question of the form of `docs/method.md` section 7.4: for a unit at a moment,
with the inputs that we had then, what is the chance of an outcome? The modules of this folder
make those inputs from the sources and from the store, for the validation of a recorded year
and for the live answer. They import no model and no module of the evaluation: a model
imports them.
"""
