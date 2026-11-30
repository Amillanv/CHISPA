"""The fusion: from the detections of the sources to events, and the facts of an event.

`store.py` is the one SQLite file, and `build.py` makes it from the raw files. `fusion.py`
groups the detections into events and gives each event a level: it reads detections only, and
never a burn scar. `issued.py` gives the events as they were at a time. `fires.py` groups the
burned pixels of a map into fires: they are the reference of the evaluation, in the same store.
Three modules say what the detections of an event show, with no fit: `fronts.py` (the groups
of VIIRS pixels of one look), `growth.py` (how far an event moved between two passes) and
`view.py` (what the sensors could see at a place). The rows of the folder `inputs/` read them.
"""
