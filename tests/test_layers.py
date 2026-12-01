"""Tests of the rules of the layers. Each folder of the package has one rule.

`sources/`: only this folder asks a source for data, and a source imports no different
source and no layer above it. `fusion/`: it reads
the sources only, and the fusion rules read detections only. `inputs/`: its modules import no
model, and they get no file from a source. `parts/`: a part reads rows only. `answers/` and
the event record: the live paths do not import the evaluation. `evaluation/`: its fixed
modules import no check and no table of the forecast. `service/`: only the command line
imports it. `trust/`: it reads the sources only and gets no file. It writes no file, except the
one candidate manifest of `chispa manifest`, and it opens a store for a read only. Only the command
line imports it. Its folder `independent/` uses no CHISPA code."""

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
# the bucket. Each module of `trust/`, also in a folder below it, must write no file and get no
# file. The one exception: `chispa manifest` creates one new candidate file, exclusively.
TRUST = SRC / "trust"
TRUST_MODULES = sorted(TRUST.rglob("*.py"))
TRUST_WRITES = {("raw_commands.py", "run_manifest"): {"open for a write (x)"}}
# The modules whose `open` takes the path first and the mode second: `os.open(path, flags)`.
PATH_FIRST = {"os", "io", "gzip", "bz2", "lzma", "codecs", "tarfile"}
FETCHES = {"requests", "ee", "urllib.request"}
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
    return set().union(*writes_by_part(text).values())


def writes_by_part(text: str) -> dict[str, set[str]]:
    """Return the writes of each top-level function or class of a module, by its name, and of the
    rest of the module under "". The import of a request is in the rest."""
    found = {"": imports_of_text(text) & FETCHES}
    for node in ast.parse(text).body:
        part = node.name if isinstance(node, ast.FunctionDef | ast.ClassDef) else ""
        found[part] = found.get(part, set()) | writes_in(node)
    return found


def writes_in(tree: ast.AST) -> set[str]:
    """Return the writes, the downloads and the write flags in one part of a module."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            if name in WRITES or name.startswith("download"):
                found.add(name)
            if name in ("open", "fdopen"):
                found |= {
                    f"{name} for a write ({m})" for m in modes_of(node) if set(m) & set("wax+")
                }
        if isinstance(node, ast.Attribute) and node.attr in WRITE_FLAGS:
            found.add(node.attr)
    return found


def modes_of(call: ast.Call) -> list[str]:
    """Return the constant modes of a call of open: the second argument of `open(path, mode)` and
    of `gzip.open(path, mode)`, the first argument of `path.open(mode)`, and `mode=`."""
    owner = getattr(call.func, "value", None)
    module = isinstance(owner, ast.Name) and owner.id in PATH_FIRST
    place = 0 if isinstance(call.func, ast.Attribute) and not module else 1
    modes = [
        *call.args[place : place + 1],
        *(word.value for word in call.keywords if word.arg == "mode"),
    ]
    return [str(mode.value) for mode in modes if isinstance(mode, ast.Constant)]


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
    assert writes_of("path.open('rb')\nos.open('x.txt', os.O_RDONLY)\ngzip.open(p)") == set()
    sample = "import requests\npath.write_text('x')\nos.open(p, os.O_WRONLY)\nopen(p, mode='a')"
    assert writes_of(sample) == {"requests", "write_text", "O_WRONLY", "open for a write (a)"}
    assert writes_of("path.open('w')\ngzip.open(p, 'wt')") == {
        "open for a write (w)",
        "open for a write (wt)",
    }
    assert writes_of("bucket.push(raw, files)\nweather.download_year(2026, p, raw)") == {
        "push",
        "download_year",
    }
    assert TRUST_MODULES
    for path in TRUST_MODULES:
        name = path.relative_to(TRUST).as_posix()
        for part, found in writes_by_part(path.read_text()).items():
            permitted = TRUST_WRITES.get((name, part), set())
            assert found <= permitted, (name, part, sorted(found - permitted))
    # The test sees the one permitted write: thus it can see a write of `path.open`.
    commands = writes_by_part((TRUST / "raw_commands.py").read_text())
    assert commands["run_manifest"] == {"open for a write (x)"}


def test_an_independent_reader_uses_no_chispa_code():
    # A relative import out of the folder, or an import by name at run time, is also a use.
    readers = sorted((TRUST / "independent").rglob("*.py"))
    assert readers
    for path in readers:
        used = {name for name in imports_of(path) if name.split(".")[0] == "chispa"}
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and node.level > 1:
                used.add("." * node.level + (node.module or ""))
            if isinstance(node, ast.Call):
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                used |= {name} if name in ("import_module", "__import__") else set()
        assert not used, (path.relative_to(SRC), sorted(used))


def test_the_trust_opens_a_store_for_a_read_only():
    # The one connection is `store_tables.connect`: a URI with `mode=ro`, which makes no file.
    for path in TRUST_MODULES:
        names = {name for name in imports_of(path) if name.startswith("sqlite3.")}
        assert not names, (path.relative_to(SRC), names)  # No `from sqlite3 import connect`.
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "connect":
                assert path.name == "store_tables.py", path.relative_to(SRC)
    assert '"?mode=ro", uri=True' in (TRUST / "store_tables.py").read_text()


def may_import_the_trust(path: Path) -> bool:
    """Return True for the command line and for a module of `trust/`, by the full path."""
    return path == SRC / "cli.py" or path.is_relative_to(TRUST)


def test_the_trust_reads_the_sources_only_and_only_the_command_line_imports_it():
    assert may_import_the_trust(SRC / "cli.py") and may_import_the_trust(TRUST / "x" / "y.py")
    for other in (SRC / "service" / "cli.py", SRC / "fusion" / "trust" / "y.py"):
        assert not may_import_the_trust(other), other
    assert TRUST_MODULES
    for path in TRUST_MODULES:
        used = {name.split(".")[1] for name in imports_of(path) if name.startswith("chispa.")}
        assert used <= {"trust", "sources", "config"}, (path.relative_to(SRC), sorted(used))
    for path in sorted(SRC.rglob("*.py")):
        used = {name for name in imports_of(path) if name.startswith("chispa.trust")}
        assert not used or may_import_the_trust(path), (path.relative_to(SRC), sorted(used))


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
    assert len(modules) == 14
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
