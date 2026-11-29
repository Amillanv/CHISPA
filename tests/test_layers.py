"""Tests of two rules of the layers. The live paths of the growth forecast, of the growth
risk, of the chance of a front and of the chance to come to an asset do not import the
evaluation. The modules of the folder `inputs` import no model: a model imports them."""

import ast
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).parent.parent / "src" / "chispa"
LIVE = ("fronts", "front_inputs", "forecast_model", "forecast_live", "forecast_files", "record")
LIVE += ("config_hash", "risk", "risk_files", "risk_weather", "risk_live", "front_chance")
LIVE += ("reach", "reach_live")
# What a module of the folder `inputs` must not import: a model, a live step, the record or
# the evaluation. A model imports the inputs, and not the other way.
ABOVE = ("confidence", "risk", "severity", "reach", "front_chance", "forecast", "record")
ABOVE += ("evaluation", "tools", "checks", "cli")


def imports_of(path: Path) -> set[str]:
    """Return each module and each name that a file imports, as dotted names."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and node.module:
            found |= {node.module} | {f"{node.module}.{alias.name}" for alias in node.names}
        elif isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
    return found


def test_the_live_paths_import_no_module_of_the_evaluation():
    for path in [*(SRC / f"{name}.py" for name in LIVE), *sorted((SRC / "inputs").glob("*.py"))]:
        used = {module for module in imports_of(path) if "evaluation" in module}
        assert not used, (path.name, sorted(used))


def test_the_live_paths_and_the_record_load_with_the_evaluation_blocked():
    # A module that the live path imports can import the evaluation. Only a real import of the
    # live path, in a new process that cannot import the evaluation, shows that.
    code = "import sys; sys.modules['chispa.evaluation'] = None; "
    code += "import chispa.forecast_live, chispa.record, chispa.risk_live, chispa.front_chance, "
    code += "chispa.reach_live"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr[-500:]


def test_the_modules_of_the_inputs_import_no_model():
    modules = sorted((SRC / "inputs").glob("*.py"))
    assert len(modules) >= 4  # The three modules of an alert, and the text of the folder.
    for path in modules:
        used = {
            module
            for module in imports_of(path)
            if any(module.startswith(f"chispa.{above}") for above in ABOVE)
        }
        assert not used, (path.name, sorted(used))
