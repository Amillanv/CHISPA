"""The commands of the checks: `chispa verify`, and the diagnostic command of each stage.

`verify` is the one command for a person: it does each check in one run. `raw-check`,
`store-check`, `fusion-check` and `model-check` do one stage with each of its options: a
maintainer uses them to examine a finding. `manifest` writes a candidate manifest of the raw
files. The command line calls this module only.
"""

import argparse
from collections.abc import Callable

from chispa import config
from chispa.trust import fusion_commands, raw_commands, store_commands, verify
from chispa.trust.model_check import model_commands

DIAGNOSTICS = {"store-check": store_commands, "fusion-check": fusion_commands}
DIAGNOSTICS |= {"model-check": model_commands}
NAMES = ("verify", "raw-check", "manifest", *DIAGNOSTICS)


def add_commands(commands: argparse._SubParsersAction) -> None:
    """Add each command of the checks to the command line."""
    verify.add_command(commands)
    raw_commands.add_commands(commands)
    for module in DIAGNOSTICS.values():
        module.add_command(commands)


def run(chosen: argparse.Namespace, writers: dict[str, Callable]) -> None:
    """Run one command of the checks. `writers` has the function that writes each kind of
    evidence of the models: only `verify` uses them."""
    if chosen.command == "verify":
        verify.run(chosen, writers)
    elif chosen.command in DIAGNOSTICS:
        DIAGNOSTICS[chosen.command].run(chosen)
    else:
        raw_commands.run(chosen, config.RAW_DIR)
