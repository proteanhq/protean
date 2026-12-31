# Comparison-eval harness

This directory holds the eval machinery for the comparison-eval epic: running a
scaffolding task through the **context-driven path**, recording it as a
replayable fixture, and scoring both approaches against a deterministic gold. It
is test-and-eval infrastructure. It is not shipped in the wheel (the wheel
packages only `src/protean`).

## The two lanes

- **Replay lane (default, CI, no model).** `pytest tests/eval` replays every
  committed transcript for the installed pack's minor and asserts the produced
  project tree hashes to the recorded value and `protean verify` is green. It
  needs no model access.
- **Live lane (opt-in, maintainer-side).** `pytest tests/eval -m live` drives a
  task through a real model, produces a project, and records the transcript. It
  doubles as the recorder. It skips when no live driver is configured.

## Scoring the two approaches

For one task the comparison (`compare(task_id)`) runs two approaches and reports,
per approach, whether `protean verify` is green, a base correctness score, and a
boundary/aggregate recovery score against the same gold:

- **Approach A (deterministic).** `build_gold` scaffolds the task's gold project
  from its `spec.json`: `protean new` (with the example slice off), then one
  `protean add aggregate <Name>` per aggregate. Scoring the gold's IR against
  itself is 1.0 by construction, so Approach A is the scorer's own oracle check.
- **Approach B (context-driven).** Replay the task's committed transcript into a
  workspace, read the produced project's IR, and score it against the gold.

Both verdicts are a fresh `protean verify` of the finished project, not a verify
the run recorded along the way: a transcript can verify green and then write a
breaking change, so the reported verdict has to describe the same project whose
IR is scored.

A replay is scored only when it still reproduces its recording. If the replayed
tree hashes differently than the recorded hash, or a re-run tool no longer
answers what the recording saw, `compare` raises `StaleTranscriptError` rather
than publishing a score for a stale transcript. Re-record the transcript from
the live lane.

### The gold and its recipe

The gold is the reference structure. Its recipe is the task's `spec.json`, a
plain data file naming the project and the aggregate(s):

```json
{"project_name": "place_order", "aggregates": ["Order"]}
```

`protean add aggregate Order` emits more than the task names: a canned command
and event, a command handler, and also a projector and a read-model. The base
rubric scores only **aggregates, fields, commands, events, and handlers**, so the
projector and read-model stay out of scope: a context-driven project that skips
them loses no points for it.

### The rubric

The correctness score is per-element partial credit: the fraction of the gold's
scored elements the produced project recovers, every element weighted equally (a
missing field counts the same as a missing aggregate). An element is recovered
when the produced IR carries one of the **same category and same class name**.
Matching uses the class name, the final segment of the IR FQN. It ignores the
full FQN because the gold and the context-driven project use different package
names. Fields match on `(aggregate class name, field name)`, so renaming the
aggregate drops every field under it. Matching is exact per category; fuzzy or
semantic matching is a later dimension.

Matching on the class name only works on a gold whose class names tell its
elements apart. A gold carrying both `sales.commands.CreateOrder` and
`billing.commands.CreateOrder` reduces them to one signature, which would shrink
the denominator and let a single produced command recover two gold elements.
`score` raises `AmbiguousGoldError` on such a gold instead of reporting that
number. The produced project is not checked the same way: the gold still asks
for one element there, so one of the produced elements matching it is a real
recovery.

### Boundary and aggregate recovery

The base rubric counts names. It cannot see whether a recovered command sits under
the right aggregate, or whether an aggregate sits in the right bounded context. A
project that recovers every element name but puts them under the wrong aggregate
scores a full 1.0 on the base rubric. `score_boundary` adds the two scores that
tell that apart, reading the per-aggregate `clusters` the base rubric only uses
for fields:

- **Placement.** Of the per-cluster elements (commands, events, handlers,
  entities) the produced project recovers by class name, the fraction it attaches
  to the correct aggregate. The denominator is the count the produced project
  recovered, so placement scores only the elements the project got back, on
  whether each landed under the right aggregate. An element the project wrote but
  attached to no aggregate at all (the IR lists it under `elements` and in no
  cluster) counts as misplaced. The same names under the wrong aggregate score
  high on the base rubric and 0 here, which is the discriminator.
- **Context.** Of the aggregates the produced project recovers, the fraction that
  sit in the bounded context the task's spec declares for them, passed to
  `score_boundary` as `contexts=spec.contexts`. The context an aggregate sits in
  is its package-relative first module segment (`Order` at `shop.order.aggregate`
  is in the `order` context), so a gold under package `sales` and a produced
  project under `app` still match on `order`. The package comes from the project
  on disk, passed to `score_boundary` as `package=`: `discover_import_package`
  reads it off the discovered `domain.py`, so a `src/<pkg>/domain.py` project
  imports as `<pkg>` and a root `domain.py` project has no package at all. The
  module names alone could not say where the package ends, because
  `order.aggregate` is either package `order` holding module `aggregate` or
  context `order` holding `aggregate.py`, and the two read the same. The spec is
  the only source of the expectation.
  The gold builder puts every aggregate in its own slice module whatever the task
  asked for, so reading those module names back would invent a layout
  requirement. A task that declares no contexts (`place_order`,
  `order_and_customer`) has its layout left unscored, and every aggregate it
  recovers matches. That covers the `place_order` shape, where the gold scaffolds
  `place_order.order.aggregate` and the replay writes a root `domain.py`. A task
  that does declare contexts is judged against the declaration, so a project that
  collapses `order_and_payment`'s two contexts into one keeps credit only for an
  aggregate that still sits in its declared context.

Both scores are `0.0` when nothing is recovered (an empty produced or gold IR),
the same guard the base rubric uses, and `score_boundary` raises the same
`AmbiguousGoldError` when the gold cannot be scored by class name. The base
`score` and its `Correctness` are unchanged; recovery is returned alongside as a
`Recovery`.

The `order_and_customer` task foregrounds placement (two aggregates, each owning
its own slice); `order_and_payment` foregrounds context (an `Order` and a
`Payment` in separate context modules). A task declares its context grouping in
`spec.json` with a `contexts` object (`{"order": ["Order"], "payment":
["Payment"]}`) instead of a flat `aggregates` list; both forms scaffold the same
gold, and a spec uses one or the other, never both. `protean add aggregate`
builds each aggregate into its own slice module, named after the class it emits,
so a context names the one aggregate whose class slugs to the context name.
`read_spec` rejects any other grouping, so a spec never scaffolds a gold whose
contexts are not the ones it declared. Aggregate names are stored as the class
the scaffold emits, so a spec writing `orderItem` reads back as the `OrderItem`
the gold carries.

What a task omits until its transcript is recorded: `compare()` loads the
task's transcript for the installed pack's minor, and it raises when that file
does not exist. `compare()` does not check the live mark; the replay lane's
guard does. So `compare()` runs both approaches only for a task with a
transcript under the current minor's directory.
The other tasks score their gold through the harness (Approach A and the
scorer), and Approach B joins them once the live lane records a transcript for
each.

### Reading Approach B's number

The scaffold's canned command and event names (`CreateOrder`, `OrderCreated`)
differ from a task-faithful project's own (`PlaceOrder`, and often no separate
event), so a context-driven project recovers some but not all of the gold's
elements. That graded distance is the intended signal: the score measures how
close the context-driven structure lands to the deterministic one.

The score is structural recall against the `add` scaffold. It is not a measure of
how faithful the project is to `task.md`. A project that builds exactly what the
task asks (a `PlaceOrder` command and no separate event) still scores below 1.0,
because the gold carries the scaffold's `CreateOrder` and `OrderCreated`. So a
more task-faithful project can score lower here. A per-task expected set of
commands, events, and fields, declared in `spec.json` and scaffolded into the
gold so the score tracks the task and not the scaffold, is not built here.
#1351's design records it; what ships is the aggregate and context grouping, and
the three seed tasks are written to the scaffold's shape.

### N-run stability

The score above is one run of one approach. Stability (`tests/eval/stability.py`)
layers a run-to-run metric on top: run a task `n` times for one approach and
report two numbers.

- **Identical-result rate.** Each run reduces to its set of IR element signatures
  (the same set the rubric scores on). Two runs are the same result when their
  signature sets are equal. The rate is the modal fraction: the share of runs
  that produced the most common signature set. It reads `1.0` when every run
  built the same structure and needs no reference run. `distinct_results` counts
  how many different structures appeared.
- **Score spread.** The mean, population standard deviation, min, and max of the
  correctness score across the runs. A stable approach reads a standard deviation
  of exactly `0.0` (population standard deviation, so one run and identical runs
  both read zero without an error).

The two axes are independent: the rate reads the signature set, the spread reads
the score. Under today's scorer the score is a function of the signature set
against a fixed gold, so the two move together. They are computed independently,
so a later scorer that adds noise to the score would leave the structural rate
unchanged.

Stability is measured on the **live lane**. Transcript replay is deterministic by
construction, so the context-driven variance number comes from the opt-in live
lane (`pytest tests/eval -m live`, the `test_live_lane_reports_context_driven_stability`
test), which drives the task `n` times through the model and scores each run. The
**deterministic path** is the zero-variance guard: `test_stability.py` re-scaffolds
the gold a few times through `run_stability` and asserts one distinct result, an
identical-result rate of `1.0`, and a score standard deviation of `0.0`, so drift
in the scaffold's signatures fails the guard. The run count is a knob
(`DEFAULT_RUNS = 10`, overridable with `n`); ten belongs to the live lane, and the
CI guard keeps `n` small because each run is a real scaffold.

## Layout

```
tests/eval/
  tasks/<task_id>/task.md          # the prompt the context-driven path sees
  tasks/<task_id>/spec.json        # the gold recipe: project name + aggregates (flat or by context)
  transcripts/<major>.<minor>.0/<task_id>.json   # recorded runs, keyed to the pack minor
  workspace.py transcript.py tools.py drivers.py runner.py   # the run harness
  discovery.py ir_probe.py spec.py gold.py scoring.py compare.py  # the scorer
```

Adding a task's gold and scoring side means adding `tasks/<task_id>/task.md` and
`tasks/<task_id>/spec.json`: `list_task_specs()` discovers the task from those two
files alone, and `build_gold` and the rubric run from them. Approach B (the
context-driven half of `compare`) also needs a recorded transcript at
`transcripts/<major>.<minor>.0/<task_id>.json`, so a new task's full comparison needs
a maintainer-side recording too (see "Recording a transcript" below).

## The transcript format

One JSON file per run, holding the pack minor, the task id, the task prompt,
the ordered assistant `turns` (each turn's text, its `tool_calls` as
`[{name, input}]`, and the `tool_results` those calls returned), a
`project_hash` of the produced tree, and the live mark: `"recorded_by": "live"`
and the `model_id` of the model that ran.

Replay never feeds a recorded result back. It recomputes every one by re-running
the tool, so the project a transcript lands is a pure function of the assistant
turns. The recorded results are the second staleness signal: replay compares
them against the recomputed ones. Either divergence means re-record, the project
hash or a tool result. The hash covers only the files the agent wrote, so on its
own it would miss a verify verdict or a diagnostic code that changed. A replay
that stops short of the recorded turns is a divergence too, since the tail then
goes unchecked.

`run_verify`'s `errors` text is left out of that comparison. An init failure
puts a traceback in it, naming files outside the workspace whose paths differ
from machine to machine, so a replay cannot reproduce it. The verdict, the codes,
the counts and the exit code are, and they are what the comparison checks.

## The agent's tools

Generic file operations plus a verify signal, and nothing else: `write_file`,
`read_file`, `list_dir`, and `run_verify` (which runs `protean verify` and
returns its verdict). The agent does **not** get `protean add`: handing it the
scaffold command would collapse the context-driven path into the deterministic
`add` path and void the comparison.

## Pack staleness

Transcripts are keyed to the minor of `PACK_VERSION`: `transcripts/0.19.0/` holds
the transcripts for every 0.19.x release. The replay lane enforces these rules:

- A patch release records nothing. Pack 0.19.1 replays the files in
  `transcripts/0.19.0/`.
- A minor release needs a live transcript recorded before the bump commit. Pack
  0.19.0 with only `transcripts/0.18.0/` fails the guard: the replay lane never
  falls back to an older minor. The message names the directory it looked in
  and `pytest tests/eval -m live`.
- A transcript that lacks `"recorded_by": "live"` or a `model_id` fails the guard,
  and the message names the file. A scripted record never carries the mark, so
  it fails. The guard checks the two fields only, so a file someone edits by
  hand to add them passes; review a transcript's diff before you commit it.
- The 0.18.0 recording declares its elements with decorators, which the
  framework no longer has. The tests that replay it are marked as expected
  failures until a new recording replaces it.
- A transcript's `pack_version` must equal its directory name, and its `task_id`
  must equal its file name.

`PACK_VERSION` is `protean.__version__`, and the recorder writes under the minor
of the version in the checkout when it runs. So for a new minor, set the new
version in the working tree first and run the live lane. Then restore the
version edit, commit only the transcript, and run the normal bump. The bump
refuses a dirty tree and searches for the old version. A recording made before the version changes lands
under the old minor's directory.

## Recording a transcript (maintainer)

The live lane uses your existing model access through a small driver you point
the harness at, so the harness ships no model dependency and no metered API key.
Set the driver as `module.path:factory`:

```bash
export PROTEAN_EVAL_LIVE_DRIVER='my_eval_driver:make_driver'
pytest tests/eval -m live
```

The factory is called as `factory(system_prompt, tool_specs)` and returns an
object with `next_turn(conversation) -> Turn | None` and a `model_id: str`
attribute naming the model it runs. `system_prompt` is the
packaged AGENTS.md plus the bundled skills at the installed pack version;
`tool_specs` describes the tools. The driver runs a normal tool-use loop:
each turn it returns the assistant's text and tool calls, and the harness feeds
the tool results back into the conversation it sees next. Returning `None` (or a
turn with no tool calls) ends the run. After the run the live lane reads the
driver's `model_id` and stamps it on the transcript with `"recorded_by": "live"`.
A driver without a non-empty `model_id` fails the lane, and nothing is saved.
The recorded transcript is written under `transcripts/<major>.<minor>.0/` for you
to commit.
