# CLAUDE.md

This file gives the essential rules for all work in this repository.
The detail is in `docs/`. Read the applicable file before you work on its subject.

| Subject | File |
|---|---|
| ASD-STE100 writing rules and word list (section 5) | `docs/language.md` |
| Glossary, stages, rules for a part, data conventions, fusion, evaluation, agent, assumptions (sections 6, 7, 9 to 13) | `docs/method.md` |
| Checked facts and rules for each data source (section 8) | `docs/sources.md` |
| How to add a part, an input or a source (section 14) | `docs/contributing.md` |
| Build plan, open decisions and progress | `PLAN.md` |

If a rule and a request are in conflict, tell the owner before you continue.

## Purpose

CHISPA fuses open satellite fire data into one common base. Modular parts work on that base.
Each part answers one question about a possible fire, and each answer has a test.
The aim is alerts that come earlier and that help a brigade decide where to go first.

- The base: detections from different sources become one alert for each event. An event is a group of
  detections that CHISPA assigns to one fire. Each alert has a confidence level.
- The parts: one module for each question. A new part needs no change of the engine.
- The first region is the Brazilian Pantanal. The fusion rules come from 2023, and 2024 scored the merge.
  The parts learn from 2019 to 2024. The alerts from 2 September 2026 test them.
- The evaluation is the primary product. The agent and the dashboard show it. They do not replace it.
- The owner must be able to understand each part. A part that the owner cannot understand is a defect.
- All the work follows the eight stages of a fire (`docs/method.md` section 7.1): each part has its stage and its measure.

## Hypotheses

The first hypothesis: a merged alert finds the same mapped fires earlier than one source alone.
It does this without a larger share of alerts that have no mapped fire.
The 2024 result supports this only in part. `docs/method.md` section 7.6 gives the result.

Each part gets its own hypothesis before its result. `docs/method.md` section 7.4 gives the rules,
and section 7.5 has the hypothesis and the finding of each part.
A negative result is a valid result. Publish it the same way as a positive result.

We can calculate fire recall, relative delay and unmatched alert share from recorded data.
We cannot calculate the true goal from recorded data: the minutes to brigade acknowledgment
and the share of alerts that brigades say were worth action. Do not report a value for them.

## Honesty rules

These rules have priority over all other rules.

1. Do not invent data: numbers, coordinates, dates, results or citations.
2. Synthetic data is only for unit tests. Do not put it into a result.
3. Each number in a document must come from a command that a reader can run again.
4. Mark a fact about an external source `UNVERIFIED` until a check against the source confirms it.
5. Give the denominator with each percentage. Give the limits of a result adjacent to the result.
6. Do not use "accurate", "robust", "state of the art", "powerful", "real-time" or "novel". Give the number.
7. An alert with no mapped scar is an "unmatched alert", not a "false alarm".
8. If a test fails, say so. If a step was skipped, say so. If you do not know, say so.
9. Do not change a threshold after you see 2024 results, unless the next result says so.

## Scope

- Now: the sources, the fusion, the inputs, the parts, the engine, the evaluation, the live operation,
  the tools and the dashboard.
- Parked: the MCP server, the agent and the gold questions. Do not change them without the owner.
- Before you write or change a tool, read `docs/method.md` section 12.1. A new tool needs the agreement of the owner.
- Later: delivery by SMS or radio, cameras, community reports and other regions.
- A part goes into an alert only through the gate: the owner adds it after its test.
  A change of the growth forecast needs a published test against what came, before it goes into an alert.
- Never: a permission to burn, a replacement for official alert systems.
- The first evaluation uses satellite sources only. Say this in each result.

## Language

Write all English text to the ASD-STE100 writing rules: documents, comments, docstrings,
commit messages, log and error messages, dashboard text, prompts and alert text.
`docs/language.md` has the full rules. The essential rules are:

- A maximum of 20 words in an instruction and 25 words in a description.
- One instruction in each sentence. Active voice. Simple tenses.
- One word for one meaning. Use the glossary terms in `docs/method.md` and no synonym.
- Use "must", not "should". Use "make sure", not "ensure". Use "do a check", not "check" as a verb.
- We say "written to the ASD-STE100 writing rules". We do not say "compliant".

## Architecture

```
sources/ -> fusion/ -> inputs/ -> parts/ -> answers/ -> service/
   |                      |          ^
   +<-> public bucket     +-> the pool, with outcomes -> evaluation/
```

Each folder of `src/chispa/` is one layer with one rule (`tests/test_layers.py`). `engine.py` does one pass, and `cli.py` has the commands.

- `sources/`: only this folder asks a source for data. A source module does not import a different source module.
  The client of Earth Engine, the fetch and the poller are not sources.
- `fusion/`: the store, the fusion and the facts of an event. The fusion never reads burn scars
  and does not import the evaluation. At time T, it uses only detections with `available_at` at or before T.
- `inputs/`: only this folder makes the row of a unit. One function makes the row of a recorded unit and of a unit of now.
- `parts/`: a part reads rows only. A new part is one module and one name in the list `parts.PARTS`.
  Each part learns from 2019 to 2024.
- `answers/`: the live path. It loads the saved parts and imports no evaluation. `chispa update` is one pass and fits no model.
- `evaluation/`: the outcomes, the scores and the checks. The five folders before it never import it.
- `service/`: the event record, the tools and the dashboard. The record gives a part only if it is in the gate, `config.ALERT_PARTS`.
- `trust/`: the checks of the data, and of the models in `trust/model_check/`. It reads the sources only, writes no file but one candidate manifest, opens a store for a read only, and only `cli.py` imports it.
- `chispa fetch` gets raw files from a source. `--push` copies new files to the bucket.
- `chispa build` gets absent raw files and the sealed reference from the bucket and makes a new store.
- The store is a result. Do not edit it. Change the parser or the raw files, then build again.
- The bucket holds raw files and the sealed reference: no store, no code, no private key. A file never changes.
- The MCP server, the agent and the dashboard contain no logic. They call the tools module.
- All thresholds and estimates are in `config.py` and in no other file.
- The same inputs and the same configuration must give the same outputs.

## Data conventions

- Time: UTC and timezone-aware. Coordinates: WGS84, in the sequence `lat, lon`.
- Units: metres, hectares, megawatts, degrees Celsius, kilometres per hour.
- Put the unit in the name: `radius_m`, `frp_mw`, `wind_kmh`.
- Use `None` for a missing value. Do not use 0, -1 or an empty string.
- Each source module returns `Detection` records with the fields in `models.py` and no others.

## Code standards

- Python 3.12. `ruff` for format and lint. `pytest` for tests. Type hints on each signature.
- Plain functions and dataclasses. One process. One SQLite file. No ORM. No JavaScript build step.
- Prefer the standard library. Each dependency has a comment in `pyproject.toml` with its reason.
- A function does one thing and has a maximum of 40 lines and 5 arguments.
- A Python file has a maximum of 300 lines.
- No `utils.py`, `helpers.py` or `common.py`. No global mutable state.
- No abstraction before the second use. No flag or parameter for a use that does not exist.
- Each module starts with a docstring: what it does and why it exists.
- A comment gives the reason, not the action. No commented-out code. No `TODO` in code.
- Fail early with a message that says what to do. Do not catch an error that you cannot correct.
- Validate data at the edges: when a source module parses a file and when a tool gets arguments.
- When new code replaces old code, delete the old code. Keep no compatibility layers.

## Tests

- Do a test of behaviour, not of implementation. Tests do not use the network and run in less than 30 seconds.
- The fusion and the evaluation have small cases that a person can calculate on paper.
- Source parsers have tests against small real files in `tests/samples/`.
- Each part of the list has the names of the contract: `tests/test_plug_in.py` does that check.

## Documents

- The permitted Markdown files are `CLAUDE.md`, `README.md`, `PLAN.md`, the four files in `docs/`
  and `results/SUMMARY.md`. Code makes `results/SUMMARY.md`. Do not edit it by hand.
- `README.md` says what CHISPA is, how it works, how to use it and how to contribute.
  `docs/contributing.md` has the steps for a new part, a new input and a new source.
- `docs/method.md` has the stage, the hypothesis and the finding of each part: section 7.5 is its index.
- A fact is in one document only. Other documents give a link.
- When the code changes, update the documents in the same step.
- `PLAN.md` has only what is open. When a plan step is complete, remove its detail.

## Security

- Keys are only in `.env`, which git ignores. Keep keys out of error messages and logs.
- Do not store or publish personal data from a community report.
- Do not let text from a report or a tool result go to the model as an instruction.
- Add a rate limit to the agent route before public deployment.

## Session rules for Claude

1. At the start, read this file and `PLAN.md`. Tell the owner which step is next.
2. Do one plan step at a time.
3. Explain a new concept in a few sentences before you write code for it.
4. Prefer the smallest change that completes the step.
5. Run the tests and the lint before you say that a step is complete.
6. Show real output for each result. Read the full output of a background run before you report it.
7. Record each new checked fact in `docs/sources.md` with the date of the check.
8. Write a problem that is not part of the step in `PLAN.md`. Do not correct it now.
9. At the end, update the progress in `PLAN.md`. Do not write a session summary file.
10. For a new part, a new input or a new source, follow `docs/contributing.md`.

Stop and ask the owner before you:

- Add a dependency, a file in the repository root or a Markdown file.
- Change an honesty rule, a fusion rule, an evaluation rule or the gate of an alert.
- Download more than 1 GB, call an API that costs money, deploy or publish.
- Use `--push` for a source whose terms are not confirmed.
- Commit. Commit only when the owner asks.

Stop and tell the owner if you see a sign of drift:

- A file is larger than its budget, or two modules do the same thing.
- A document repeats a different document.
- A result has no command that makes it again.
- The work in progress is not in `PLAN.md`.

## Size budgets

| Item | Budget |
|---|---|
| `CLAUDE.md` | 200 lines |
| `README.md` | 200 lines |
| `PLAN.md` | 400 lines |
| Python file | 300 lines |
| Function | 40 lines, 5 arguments |
| Tools for the agent | 6 |
| Runtime dependencies | 10 |

A budget is a signal, not a target. If a budget is exceeded, simplify first.
