"""What each test gets: the data folders of the test, not those of this computer.

Two guards keep a test away from the operational data. Each guard works with no help from the
other one:

1. The fixture moves each path of `config.py` below the folder of the test. It uses the paths
   that the file gives, read before a test changes one. Thus the sequence of the paths has no
   effect. (The first form compared each path with a path that it had moved already: it moved
   only `DATA_DIR`. On 2026-12-01 a test then wrote into `data/raw`.)
2. An audit hook stops each write into the folders `data` and `results` of this repository, and
   each SQLite connection to a file in them. It does not read `config.py`. Thus a path that the
   fixture does not move, or a path in the text of a test, is stopped.

The audit hook is an added safeguard, not a security boundary. Its limits:

- It sees only the events of Python. Native code that opens a file itself is not seen: the HDF5
  library of netCDF4, a C extension, `ctypes`. After a SQLite connection, the writes of SQLite
  are not seen (the connection itself is stopped).
- A process that a test starts (`subprocess`, `os.system`, `os.fork` and a new program) does not
  get the hook.
- It compares the real path at the time of the event. A folder that changes to a symlink after
  that time is not seen.
- It knows only `data` and `results` of the checkout that runs the tests. Run the tests in a
  disposable checkout with no operational data: that is the boundary that this file cannot give.
"""

import os
import sys
from pathlib import Path

import pytest

from chispa import config

# The paths of `config.py` as the file gives them, before a test changes one.
PATHS = {name: value for name, value in vars(config).items() if isinstance(value, Path)}
REPOSITORY = Path(__file__).resolve().parent.parent
PROTECTED = tuple(os.path.realpath(REPOSITORY / name) for name in ("data", "results"))
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
# The audit events that change a file or a folder. Their first argument, or their first two
# arguments, are paths.
ONE_PATH = {"os.remove", "os.rmdir", "os.mkdir", "os.chmod", "os.chown", "os.truncate"}
ONE_PATH |= {"os.utime", "shutil.rmtree", "sqlite3.connect"}
TWO_PATHS = {"os.rename", "os.link", "os.symlink", "shutil.copyfile", "shutil.copytree"}
TWO_PATHS |= {"shutil.move"}


def is_protected(path: object) -> bool:
    """Return True if a path is in an operational folder of this repository."""
    if path is None or isinstance(path, int):
        return False  # A file number: its file was opened before, with its own check.
    try:
        full = os.path.realpath(os.fsdecode(path))
    except (TypeError, ValueError):
        return False
    return any(full == folder or full.startswith(folder + os.sep) for folder in PROTECTED)


def stop_a_write(event: str, arguments: tuple) -> None:
    """Stop an event that changes a file in an operational folder."""
    if event == "open":
        mode, flags = str(arguments[1] or ""), arguments[2] or 0
        paths = arguments[:1] if flags & WRITE_FLAGS or set(mode) & set("wax+") else ()
    elif event in ONE_PATH:
        paths = arguments[:1]
    elif event in TWO_PATHS:
        paths = arguments[:2]
    else:
        return
    for path in paths:
        if is_protected(path):
            raise PermissionError(f"A test must not change the operational data: {path}")


sys.addaudithook(stop_a_write)


@pytest.fixture(autouse=True)
def data_of_the_test(monkeypatch, tmp_path):
    for name, value in PATHS.items():
        if value.is_absolute():
            raise RuntimeError(f"config.{name} is an absolute path. A test cannot move it.")
        monkeypatch.setattr(config, name, tmp_path / value)
