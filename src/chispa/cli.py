"""The command line: one entry point for each step of the work.

One command for each step lets a reader make each result again.
"""

import argparse
import os
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

from dotenv import load_dotenv

from chispa import config, engine
from chispa.evaluation import evidence, live_scores, scores
from chispa.evaluation.checks import checks, severity_evidence
from chispa.evaluation.forecast import forecast_checks, forecast_evidence, forecast_weather
from chispa.evaluation.report import write_summary, write_tables
from chispa.evaluation.run import evaluate
from chispa.fusion.build import build_store
from chispa.fusion.store import open_store
from chispa.service import watch
from chispa.service.web import server
from chispa.sources import bucket, fetch, firms, live, scars
from chispa.trust import commands as trust_commands

# The commands that make results. A test year needs `--test-run` for them.
RESULTS = ("evaluate", "burn", "candidates", "curve", "pixels", "advance", "images")
RESULTS += ("visibility", "growth", "severity", "fronts", "flames", "reach")
NOT_BUILT = {"mcp": "Start the MCP server.", "grade": "Grade the answers to the gold questions."}
# The fetch of the weather test: the hours of IFS that the fronts of one year need. The
# evaluation knows those fronts, thus `sources/fetch.py` does not start this fetch.
TEST_WEATHER = "openmeteo"
# The checks of one fused year, with the words of their help: "Make the ... of one fused year."
CHECKS = {
    "burn": "burn check",
    "images": "image check",
    "visibility": "visibility table",
    "candidates": "table of the candidates for the burned ground",
    "curve": "burn curve of the boxes of the burn check",
    "pixels": "table of the burned pixels of the rule against the map",
    "advance": "table of the advance of VIIRS against the new burned ground",
    "growth": "growth table",
    "severity": "severity tables",
    "reach": "reach tables",
    "fronts": "table of the fronts",
    "flames": "table of the fronts against the flames of Sentinel-2",
}


def main(arguments: list[str] | None = None) -> None:
    """Read the command and run it."""
    parser = argparse.ArgumentParser(prog="chispa", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    add_record_commands(commands)
    add_result_commands(commands)
    for name, text in NOT_BUILT.items():
        commands.add_parser(name, help=f"{text} Not built.")
    chosen = parser.parse_args(arguments)
    load_dotenv()
    permit_year(chosen)
    if chosen.command in NOT_BUILT:
        parser.exit(1, f"The command '{chosen.command}' is not built.\n")
    run(chosen)


def add_record_commands(commands: argparse._SubParsersAction) -> None:
    """Add the commands of the record and of the live operation."""
    commands.add_parser("check", help="Do a check of the keys and the logins.")
    get = commands.add_parser("fetch", help="Get the raw files of one source for one year.")
    get.add_argument("source", choices=[*fetch.YEAR_SOURCES, TEST_WEATHER, *fetch.FIXED_SOURCES])
    get.add_argument("--year", type=int, help="Necessary for a source that has years.")
    get.add_argument("--push", action="store_true", help="Also copy new files to the bucket.")
    build = commands.add_parser("build", help="Make the store from the raw files.")
    build.add_argument("--offline", action="store_true", help="Do not get files from the bucket.")
    trust_commands.add_commands(commands)
    fusion = commands.add_parser("fuse", help="Replay one year of detections into events.")
    fusion.add_argument("--year", type=int, required=True)
    poll = commands.add_parser("poll", help="Do one pass of the live poller: record the new rows.")
    since = "Read back the GOES scans and the INPE files to this UTC time, to fill a hole: "
    since += "2026-11-20T00:00:00+00:00. It does not change the FIRMS request."
    poll.add_argument("--since", type=datetime.fromisoformat, help=since)
    commands.add_parser("update", help="Do one pass of the engine: the store to the answers.")
    commands.add_parser("watch", help="Send each text that is due: the report or an alarm.")
    dashboard = commands.add_parser("serve", help="Start the dashboard on this computer.")
    dashboard.add_argument("--port", type=int, default=8000)


def add_result_commands(commands: argparse._SubParsersAction) -> None:
    """Add the commands that make results: the evaluation, the checks, the parts, the forecast."""
    evaluation = commands.add_parser("evaluate", help="Compare one fused year with the fires.")
    evaluation.add_argument("--year", type=int, required=True)
    evaluation.add_argument("--test-run", action="store_true", help="Permit the test year.")
    for name, text in CHECKS.items():
        check = commands.add_parser(name, help=f"Make the {text} of one fused year.")
        check.add_argument("--year", type=int, required=True)
        check.add_argument("--test-run", action="store_true", help="Permit the test year.")
        if name == "curve":
            each = "Measure each event of the year in the biome, not the boxes of the burn check."
            check.add_argument("--events", action="store_true", help=each)
        if name == "images":
            look = "1: the first look. 2: the same events again and boxes with no fire."
            check.add_argument("--look", type=int, choices=(1, 2), default=1, help=look)
        if name == "severity":
            check.add_argument("--evidence", type=Path, help="Write the rows of the alerts here.")
    for name, text in scores.COMMANDS.items():
        one = commands.add_parser(name, help=text)
        if name == "scores":
            evidence.add_options(one)
    commands.add_parser("score", help="Score the saved live answers against what came.")
    forecast = commands.add_parser("forecast", help="Make the growth forecast of the fronts.")
    forecast.add_argument("--test-run", action="store_true", help="Also score the test years.")
    forecast.add_argument("--evidence", type=Path, help="Write the evidence of the forecast here.")
    control = "With --evidence: give the answers a random sequence first (a negative control)."
    forecast.add_argument("--control", type=int, metavar="SEED", help=control)
    runs = forecast.add_mutually_exclusive_group()
    for name, text in forecast_checks.ACTIONS.items():
        runs.add_argument(f"--{name}", dest="action", action="store_const", const=name, help=text)


def run(chosen: argparse.Namespace) -> None:
    """Run the command that a person chose."""
    command, project = chosen.command, partial(read_setting, "EE_PROJECT")
    if command == "check":
        check()
    elif command == "fetch":
        run_fetch(chosen.source, chosen.year, chosen.push)
    elif command == "build":
        run_build(chosen.offline)
    elif command in trust_commands.NAMES:
        run_trust(chosen)
    elif command == "fuse":
        print(engine.fuse_year(open_store(config.STORE_PATH), chosen.year))
    elif command == "evaluate":
        run_evaluate(chosen.year)
    elif command in ("advance", "pixels", "candidates", "burn", "flames"):
        # These checks have one form: a year, and the project of Earth Engine.
        getattr(checks, f"run_{command}")(chosen.year, project)
    elif command == "curve":
        (checks.run_event_curves if chosen.events else checks.run_curve)(chosen.year, project)
    elif command == "images":
        checks.run_images(chosen.year, project, chosen.look)
    elif command == "severity" and chosen.evidence is not None:
        print(severity_evidence.run(chosen.year, chosen.evidence))
    elif command in CHECKS:
        checks.run_table(command, chosen.year)
    elif command in scores.COMMANDS:
        run_scores(chosen)
    elif command == "score":
        print(live_scores.run(config.ANSWERS_DIR, config.POOL_DIR, config.RESULTS_DIR))
    elif command == "forecast":
        run_forecast(chosen)
    elif command == "poll":
        run_poll(chosen.since)
    elif command == "update":
        # One pass of the engine (`engine.py`): each step gives one line.
        print("\n".join(engine.run(datetime.now(UTC), os.environ.get("EE_PROJECT"))))
    elif command == "watch":
        run_watch()
    else:
        server.serve(chosen.port)


def run_forecast(chosen: argparse.Namespace) -> None:
    """Run a command of the growth forecast, or write its evidence."""
    if chosen.evidence is not None:
        print(forecast_evidence.run(chosen.evidence, chosen.control))
    elif chosen.control is not None:
        raise SystemExit("--control is for --evidence only.")
    else:
        forecast_checks.run(chosen.action, chosen.test_run)


def run_scores(chosen: argparse.Namespace) -> None:
    """Run a command of the pool: the rows, the fit, the scores, or the evidence of the scores."""
    if getattr(chosen, "evidence", None) is not None:
        print(evidence.run(chosen.evidence, chosen.control))
    elif getattr(chosen, "control", None) is not None:
        raise SystemExit("--control is for --evidence only.")
    else:
        print(scores.run(chosen.command))


def run_trust(chosen: argparse.Namespace) -> None:
    """Run a command of the checks. The trust layer writes no file: the evidence of `verify` is
    made here, and the check gets the error of each writer that failed, by its path."""
    writers = {"pool": evidence.run, "forecast": forecast_evidence.run}
    writers["severity"] = severity_evidence.run
    chosen.failed = {}
    for writer, arguments, path in trust_commands.evidence(chosen):
        try:
            writers[writer](*arguments)
        except (RuntimeError, OSError, ValueError) as error:
            chosen.failed[str(path)] = str(error)
    trust_commands.run(chosen)


def run_watch() -> None:
    """Send each text that is due, and stop with an error if one did not go out."""
    key, phone = read_setting("TEXTBELT_KEY"), read_setting("ALERT_PHONE_NUMBER")
    done = watch.run(
        config.RAW_DIR, datetime.now(UTC), partial(watch.send_text, phone=phone, key=key)
    )
    for kind, sent in done:
        print(f"watch: the text '{kind}' {'went out' if sent else 'failed'}.")
    if not all(sent for _, sent in done):
        raise SystemExit(1)  # The service then shows the run as failed.


def permit_year(chosen: argparse.Namespace) -> None:
    """Stop a command that makes results for a test year, unless the person asked for that run.

    A test year scores a part one time. A run by accident shows its results too early.
    """
    test_years = (config.TEST_YEAR, config.PART_TEST_YEAR)
    if chosen.command in ("fronts", "flames", "reach"):  # The test years of the forecast (7.4).
        test_years = config.FRONT_TEST_YEARS
    if chosen.command in RESULTS and chosen.year in test_years and not chosen.test_run:
        role = config.YEAR_ROLES.get(chosen.year, "test year of this part")
        raise SystemExit(
            f"{chosen.year} is the {role}. Freeze the rules of the part first, then add --test-run."
        )


def read_setting(name: str) -> str:
    """Return a value from the environment, or stop with an instruction."""
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"{name} is not set. Add it to the file .env. README.md gives the setup.")
    return value


def check() -> None:
    """Show if each external access works."""
    print(f"Bucket: public read works. {len(bucket.list_objects())} raw files.")
    status = firms.key_status(read_setting("FIRMS_API_KEY"))
    used, limit = status["current_transactions"], status["transaction_limit"]
    print(f"FIRMS: key works. {used} of {limit} transactions used.")
    bands = scars.check_access(read_setting("EE_PROJECT"))
    print(f"Earth Engine: login works. Found {', '.join(bands)}.")


def run_fetch(source: str, year: int | None, push: bool) -> None:
    """Download the raw files of one source from its origin. This does not change the store."""
    if year is None and source not in fetch.FIXED_SOURCES:
        raise SystemExit("Give the year: --year 2024.")
    if source == TEST_WEATHER:
        files = forecast_weather.fetch(year, config.STORE_PATH, config.RAW_DIR)
    else:
        files = fetch.run(source, year, read_setting)
    print(f"{source}: {len(files)} raw files are on disk.")
    if push:
        new_files = bucket.push(config.RAW_DIR, bucket.source_files(config.RAW_DIR, source))
        print(f"{source}: {new_files} new files copied to the bucket.")


def run_build(offline: bool) -> None:
    """Get absent raw files and reference files from the bucket, then make the store again."""
    if not offline:
        print(f"Bucket: {bucket.pull(config.RAW_DIR)} files downloaded.")
        folders = (config.REFERENCE_DIR, config.REFERENCE_ANCHOR_DIR)
        print(f"Reference: {bucket.pull_reference(*folders)} files downloaded.")
    for source, (files, detections, rejected) in build_store(
        config.RAW_DIR, config.STORE_PATH
    ).items():
        print(f"{source}: {files} files, {detections} records, {rejected} rows rejected.")


def run_evaluate(year: int) -> None:
    """Write the result tables of one year."""
    write_tables(evaluate(year, config.STORE_PATH, config.RAW_DIR), year, config.RESULTS_DIR)
    write_summary(config.RESULTS_DIR)
    print(f"{year}: the tables are in {config.RESULTS_DIR / str(year)}. See results/SUMMARY.md.")


def run_poll(since: datetime | None) -> None:
    """Do one pass of the live poller: record each new row with the time of the pass.

    A pass does not change the store. Thus a small server can record, and `update` can run
    on a different computer that has a copy of the logs.
    """
    if since is not None and since.utcoffset() is None:
        raise SystemExit("Give --since with a time zone: 2026-11-20T00:00:00+00:00.")
    if since is not None and since < config.LIVE_START:
        start = config.LIVE_START.date()
        raise SystemExit(f"The live logs start on {start}. For the days before it, use `fetch`.")
    now = datetime.now(UTC)
    results = live.poll(config.RAW_DIR, read_setting("FIRMS_API_KEY"), now, since)
    back = max(since or now - config.LIVE_LOOKBACK, config.LIVE_START).astimezone(UTC)
    print(f"asked: FIRMS for {config.LIVE_FIRMS_DAYS} days. INPE from {back:%Y-%m-%d %H:%M} UTC.")
    print(
        "asked: GOES from the same time, or from the newest scan that a pass read if it is older."
    )
    for source in ("firms", "goes", "inpe"):
        of_source = [result for result in results if result["source"] == source]
        failed = [result["result"] for result in of_source if result["result"] != "ok"]
        new_rows = sum(result["new_rows"] for result in of_source)
        print(f"{source}: {len(of_source)} items, {new_rows} new rows, {len(failed)} failed.")
        for text in sorted(set(failed)):
            print(f"  {text}")
