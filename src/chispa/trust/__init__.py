"""The trust of the data: the checks that the data did not change and agrees with its origin.

`chispa verify` compares the raw files with a manifest (`raw_check.py`), with the public bucket
and with a second copy from the providers. These modules read files only. They change, download
and approve nothing. One command writes: `chispa manifest` writes one candidate manifest to a new
file outside the repository (`raw_commands.py`). Only the command line imports this folder.
"""
