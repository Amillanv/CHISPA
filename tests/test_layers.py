"""Tests of the rules of the layers. Each folder of the package has one rule.

`sources/`: only this folder asks a source for data, and a source imports no different
source and no layer above it. `fusion/`: it reads
the sources only, and the fusion rules read detections only. `inputs/`: its modules import no
model, and they get no file from a source. `parts/`: a part reads rows only. `answers/` and
the event record: the live paths do not import the evaluation. `evaluation/`: its fixed
modules import no check and no table of the forecast. `service/`: only the command line
imports it. `trust/`: it reads the sources only, writes no file and gets no file, and only the
command line imports it."""

import ast
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).parent.parent / "src" / "chispa"
LIVE = ("fusion/fronts", "service/record", "config_hash", "sources/weather_fetch")
# What a module of the folder `inputs` must not import: a model, a live step, the record or
# the evaluation. A model imports the inputs, and not the other way.
ABOVE = ("parts", "answers", "service", "evaluation", "engine", "cli")
# The modules of `sources/` that are not one source: the client of Earth Engine, the poll log
# and the estimate of an arrival, which the sources share, and the steps that start the sources.
SHARED, STEPS = (("earthengine", "polls", "arrival"), ("fetch", "live", "weather_fetch"))
# The checks of the data (`chispa verify`) read the names and the forms of each source and list
# the bucket. They must write no file and get no file: a test below does a check of that. A new
# module of `trust/` gets this rule. Only `raw_commands` writes: one candidate manifest.
CHECKS = sorted(
    path.stem
    for path in (SRC / "trust").glob("*.py")
    if path.stem not in ("__init__", "raw_commands")
)
# What a module of the check must not call: a write, a removal, a change of a file, or a fetch.
WRITES = {"write_text", "write_bytes", "unlink", "rename", "replace", "rmdir", "mkdir", "makedirs"}
WRITES |= {"remove", "removedirs", "rmtree", "truncate", "chmod", "chown", "utime", "symlink"}
WRITES |= {"link", "touch", "mkfifo", "savez", "savez_compressed", "save", "copy", "copyfile"}
WRITES |= {"move", "push", "pull", "upload", "has_day"}
WRITE_FLAGS = {"O_WRONLY", "O_RDWR", "O_CREAT", "O_TRUNC", "O_APPEND"}
# IFS stands in for ERA5-Land: its module writes the weather in the form of that source.
SAME_FORM = {"openmeteo": {"weather"}}
# What a part must not import: it reads rows only, and not the store, a source or the evaluation.
NOT_FOR_A_PART = ("chispa.fusion", "chispa.sources", "chispa.evaluation", "sqlite3")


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
    folders = [*sorted((SRC / "inputs").glob("*.py")), *sorted((SRC / "answers").glob("*.py"))]
    assert len(folders) >= 13
    for path in [*(SRC / f"{name}.py" for name in LIVE), *folders]:
        used = {module for module in imports_of(path) if "evaluation" in module}
        assert not used, (path.name, sorted(used))


def test_the_live_paths_and_the_record_load_with_the_evaluation_blocked():
    # A module that the live path imports can import the evaluation. Only a real import of the
    # live path, in a new process that cannot import the evaluation, shows that.
    code = "import sys; sys.modules['chispa.evaluation'] = None; "
    code += "import chispa.answers.forecast_live, chispa.service.record"
    code += ", chispa.answers.alert_answers"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr[-500:]


def test_the_modules_of_the_inputs_import_no_model():
    modules = sorted((SRC / "inputs").glob("*.py"))
    assert len(modules) >= 7  # The five modules of an alert, that of a front, and the text.
    for path in modules:
        used = {
            module
            for module in imports_of(path)
            if any(module.startswith(f"chispa.{above}") for above in ABOVE)
        }
        assert not used, (path.name, sorted(used))


def fetches_of(text: str) -> set[str]:
    """Return what a file does to get data from outside: the modules that it imports for a
    request, and the calls of a function that gets a file from a source."""
    tree, found = ast.parse(text), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import | ast.ImportFrom):
            module = getattr(node, "module", None)
            names = {alias.name for alias in node.names} | {module}
            names |= {f"{module}.{alias.name}" for alias in node.names}
            found |= names & {
                "requests",
                "ee",
                "chispa.sources.earthengine",
                "chispa.sources.bucket",
            }
        if isinstance(node, ast.Call):
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            if name.startswith("download") or name == "has_day":
                found.add(name)
    return found


def test_the_modules_of_the_inputs_get_no_file_from_a_source():
    # The check finds a request and a download, and not a read of a file or of a query.
    assert fetches_of("import requests\nweather.download_year(2024, project, raw)") == {
        "requests",
        "download_year",
    }
    assert fetches_of("openmeteo.cover(raw, places, days)\ncursor.fetchmany(5)") == set()
    for text in ("from chispa.sources import earthengine", "from chispa.sources import bucket"):
        assert len(fetches_of(text)) == 1, text
    for path in [*sorted((SRC / "inputs").glob("*.py")), *sorted((SRC / "parts").glob("*.py"))]:
        assert not fetches_of(path.read_text()), path.name


def test_a_part_reads_rows_only():
    modules = sorted((SRC / "parts").glob("*.py"))
    assert len(modules) >= 7  # The text of the folder, the shared module and the five parts.
    for path in modules:
        used = {
            module
            for module in imports_of(path)
            if any(module.startswith(name) for name in NOT_FOR_A_PART)
        }
        assert not used, (path.name, sorted(used))


def test_only_the_command_line_imports_the_service():
    below = [path for path in sorted(SRC.rglob("*.py")) if "service" not in path.parts]
    assert len(below) > 90
    for path in below:
        used = {module for module in imports_of(path) if module.startswith("chispa.service")}
        assert not used or path.name == "cli.py", (path.name, sorted(used))


def test_a_source_imports_no_different_source_and_no_layer_above():
    modules = sorted((SRC / "sources").glob("*.py"))
    assert len(modules) > 25
    for path in modules:
        used = [name.split(".")[1:] for name in imports_of(path) if name.startswith("chispa.")]
        above = {name[0] for name in used} - {"sources", "config", "models", "grid"}
        assert not above, (path.name, sorted(above))
        others = {name[1] for name in used if name[0] == "sources" and len(name) > 1}
        others -= {path.stem, *SHARED, *SAME_FORM.get(path.stem, ())}
        assert not others or path.stem in STEPS, (path.name, sorted(others))


def writes_of(text: str) -> set[str]:
    """Return what a file does that can change a file or get data: the calls of a writer or a
    download, a flag that opens a file for a write, an open mode for a write, and a request."""
    found = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            if name in WRITES or name.startswith("download"):
                found.add(name)
            modes = [*node.args[1:2], *(word.value for word in node.keywords if word.arg == "mode")]
            texts = [mode.value for mode in modes if isinstance(mode, ast.Constant)]
            if name in ("open", "fdopen") and any(set(str(mode)) & set("wax+") for mode in texts):
                found.add(f"{name} for a write")
        if isinstance(node, ast.Attribute) and node.attr in WRITE_FLAGS:
            found.add(node.attr)
    return found | (imports_of_text(text) & {"requests", "ee", "urllib.request"})


def imports_of_text(text: str) -> set[str]:
    """Return each module that a text imports."""
    found = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found


def test_the_checks_of_the_data_write_no_file_and_get_no_file():
    # The check finds a write and a request, and not a read.
    assert writes_of("open(path, 'rb')\nos.open(path, os.O_RDONLY)\nfile.read()") == set()
    sample = "import requests\npath.write_text('x')\nos.open(p, os.O_WRONLY)\nopen(p, mode='a')"
    assert writes_of(sample) == {"requests", "write_text", "O_WRONLY", "open for a write"}
    assert writes_of("bucket.push(raw, files)\nweather.download_year(2026, p, raw)") == {
        "push",
        "download_year",
    }
    assert len(CHECKS) >= 12
    for name in CHECKS:
        path = SRC / "trust" / f"{name}.py"
        assert not writes_of(path.read_text()), (path.name, sorted(writes_of(path.read_text())))


def test_the_trust_reads_the_sources_only_and_only_the_command_line_imports_it():
    modules = sorted((SRC / "trust").glob("*.py"))
    assert len(modules) >= 14
    for path in modules:
        used = {name.split(".")[1] for name in imports_of(path) if name.startswith("chispa.")}
        assert used <= {"trust", "sources", "config"}, (path.name, sorted(used))
    for path in sorted(SRC.rglob("*.py")):
        used = {name for name in imports_of(path) if name.startswith("chispa.trust")}
        assert not used or "trust" in path.parts or path.name == "cli.py", (path.name, sorted(used))


def test_the_fusion_reads_detections_only_and_no_layer_above():
    modules = sorted((SRC / "fusion").glob("*.py"))
    assert len(modules) == 9
    for path in modules:
        used = {name.split(".")[1] for name in imports_of(path) if name.startswith("chispa.")}
        # The module of the fusion rules reads no source, thus no burn scar.
        below = {"config", "models"} if path.name == "fusion.py" else {"fusion", "sources", "grid"}
        assert used <= below | {"config", "models"}, (path.name, sorted(used))


def test_the_fixed_modules_of_the_evaluation_import_no_check_and_no_forecast_table():
    modules = sorted((SRC / "evaluation").glob("*.py"))
    assert len(modules) == 13
    for path in modules:
        used = {name for name in imports_of(path) if name.startswith("chispa.evaluation.")}
        folders = {name for name in used if name.split(".")[2] in ("checks", "forecast")}
        assert not folders, (path.name, sorted(folders))


def test_only_the_sources_ask_for_data_from_outside():
    # The watch sends a text to a person: it gets no data.
    for path in sorted(SRC.rglob("*.py")):
        asks = imports_of(path) & {"ee", "requests"}
        permitted = "sources" in path.parts or path.name == "watch.py"
        assert not asks or permitted, (path.name, sorted(asks))
