"""The service: what CHISPA gives to the outside, from the store and the saved answers.

`record.py` makes the event record: all that CHISPA can say about one event at one time.
`history.py` and `region.py` give it the history of an event and the activity of a region.
`tools.py` has the functions that answer a question, and `web/` shows their answers on the
dashboard. `watch.py` sends a text to the owner about the poller and the engine. A module of
this folder fits no model and makes no row: it reads the store, the facts of an event and the
files that the engine saved.
"""
