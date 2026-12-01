"""The independent readers: they check CHISPA with no CHISPA code.

A reader of this folder imports no module of `chispa`. It reads a raw file with the standard
library and the store with SQL, and it has its own reading of the provider documents. Thus an
error of the implementation does not repeat in the check of it. `tests/test_layers.py` does a
check of this rule. The scripts of the record of 2026-12-01 stay outside the repository.
"""
