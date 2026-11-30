"""The checks of the stages: one module for each check, and `checks.py` with their commands.

A check compares one fact or one answer of an alert with a different instrument: the burn
check and the burn curve (Sentinel-2), the image check (a person), the pixels of the annual
map, the advance of VIIRS, the growth, the visibility, the flames, the severity and the reach.
`docs/method.md` section 11 has the rules and the result of each check.
"""
