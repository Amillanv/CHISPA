"""The answers: the fixed step that makes the rows of now and saves what each part says.

`alert_answers.py` makes the row of each alert with a new moment, asks each part of the list
`parts.PARTS` for its answer, and saves one file for each alert and moment. `forecast_live.py`
does the same for the fronts of the newest looks, with the trees of the growth forecast, and
`forecast_files.py` has the files of a look. A file does not change after it is saved: a
later run scores it against what came. A module of this folder imports no module of the
evaluation: it loads the saved parts.
"""
