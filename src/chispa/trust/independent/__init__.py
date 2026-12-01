"""The independent readers: they check CHISPA with no CHISPA code.

A reader of this folder imports no module of `chispa`, and `tests/test_layers.py` does a check of
this rule. It reads a raw file with the standard library or NumPy, and the store with SQL. Thus an
error in the code of CHISPA does not repeat in the check of it. A reading of a provider document
can still be the same in the two: each such reading is in `docs/sources.md`, and a reading that no
check of the provider confirmed stays marked `UNVERIFIED` there and in the reader. The scripts of
the record of 2026-12-01 stay outside the repository.
"""
