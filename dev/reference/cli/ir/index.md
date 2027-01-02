# `protean ir`

The `protean ir` command group inspects a domain's Intermediate Representation (IR), the machine-readable JSON document that captures domain topology after initialization.

All commands accept a `--domain` option to specify the domain module path.

## Commands

| Command            | Description                                            |
| ------------------ | ------------------------------------------------------ |
| `protean ir show`  | Generate and display the domain's IR                   |
| `protean ir diff`  | Compare two IR snapshots and classify breaking changes |
| `protean ir check` | Check whether the materialized IR is fresh or stale    |

## `protean ir show`

Loads the domain, calls `domain.init()`, and outputs the IR as JSON or a human-readable summary.

```
# Full JSON output (pipe to jq, save to file, etc.)
protean ir show --domain=my_app.domain

# Human-readable summary with element counts and cluster details
protean ir show --domain=my_app.domain --format=summary

# Save a canonical baseline for version control (no volatile timestamp)
protean ir show --domain=my_app.domain --canonical > .protean/ir.json
```

**Options**

| Option           | Description                                                                                                                                                                    | Default |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------- |
| `--domain`, `-d` | Path to the domain module (e.g. `my_app.domain`). Uses the same [domain discovery](https://docs.proteanhq.com/dev/reference/cli/project/discovery/index.md) as other commands. | `.`     |
| `--format`, `-f` | Output format: `json` or `summary`                                                                                                                                             | `json`  |
| `--canonical`    | Omit the volatile `generated_at` timestamp (json format only)                                                                                                                  | `false` |

**Canonical baseline output**

By default the JSON output includes a `generated_at` materialization timestamp, which changes on every regeneration. When committing `.protean/ir.json` as a baseline for `protean ir diff`, that timestamp is pure noise: it produces a one-line diff on every `protean ir show` even when nothing about the domain changed.

Pass `--canonical` to omit `generated_at`. The `$schema`, `ir_version`, `checksum`, and `elements` keys are retained (they are content-derived or version markers, and are ignored by `ir diff`/`ir check` alike). A canonical baseline therefore changes **only** when the domain contract or the IR schema version changes.

`--canonical` has no effect with `--format=summary`, which never prints the timestamp.

**JSON output**

The full IR document, pretty-printed with 2-space indentation. Contains the sections `domain`, `contracts`, `clusters`, `projections`, `flows`, `elements`, and `diagnostics`, plus `upcasters` and `enrichers` when the domain registers any, `shared_types` when a field records a `shared_type` or a `content_shared_type`, and `value_objects` when a value object that is neither abstract nor internal to the framework belongs to no cluster. See the [IR specification](https://docs.proteanhq.com/dev/reference/ir-specification/index.md) for the complete structure reference.

Logs are written to stderr, so the JSON on stdout is safe to pipe (`protean ir show ... | jq`) or redirect to a file without log lines corrupting it.

When the domain fails to load, the command writes the error to stderr, leaves stdout empty and exits 1. A `--format` other than `json` or `summary` also exits 1.

**Summary output**

A compact overview showing:

- Domain name, IR version, and checksum
- Element counts by type (table)
- Cluster breakdown (entities, value objects, commands, events per aggregate)
- Diagnostic warnings, if any

```
Domain: Ordering
IR Version: 0.5.0
Checksum: sha256:a1b2c3d4...

     Element Counts
┏━━━━━━━━━━━━━━━━━━┳━━━━━━━┓
┃ Element Type      ┃ Count ┃
┡━━━━━━━━━━━━━━━━━━╇━━━━━━━┩
│ AGGREGATE         │     2 │
│ COMMAND           │     3 │
│ COMMAND_HANDLER   │     2 │
│ EVENT             │     4 │
│ EVENT_HANDLER     │     1 │
│ ENTITY            │     1 │
│ VALUE_OBJECT      │     1 │
└───────────────────┴───────┘

Clusters: 2
  Order: 1 entities, 1 VOs, 2 commands, 3 events
  Payment: 0 entities, 0 VOs, 1 commands, 1 events
```

## `protean ir diff`

Compare two IR snapshots and classify changes as breaking or safe.

```
# Auto-baseline: compare live domain against .protean/ir.json
protean ir diff --domain my_app.domain

# Compare against a git commit
protean ir diff --domain my_app.domain --base HEAD

# Compare two explicit files
protean ir diff --left baseline.json --right current.json

# Rate the removal of deprecated elements and fields for release 2.3
protean ir diff --domain my_app.domain --base HEAD --current-version 2.3
```

**Model diff (`--format=event-model`).** The default `text` and `json` formats report changes in IR vocabulary: elements, fields, handlers, contracts. `--format=event-model` renders the same diff in EventModeling slice vocabulary instead, so a pull-request reviewer reads it as slices. An added command is a new slice, a removed projection is a removed read model, and a projection that gained a field is a changed slice. The event-model format reports only the participants the event model draws: commands, the aggregate, non-fact events, read models, and automations. For a change confined to anything else, it prints `No model changes.`.

The diff judges each side against its own snapshot. A removed event counts only if it was a non-fact event on the left. A consumer (a projector, event handler, or process manager) counts only where its handlers match a non-fact event. So the diff leaves out a handler wired to nothing or to a fact event, the same way the diagram leaves its node out. An event that gains or loses its fact flag is drawn on one side only, so it reads as added or removed with the reason in parentheses.

A consumer's node comes and goes with the events around it. When the event that a projector or a handler matches is removed or turns into a fact event, the diagram drops that consumer's node. The diff then reports the consumer as removed, even though the consumer itself never changed. The reverse reads as added. The same rule runs the other way: adding or dropping a route to an event no slice draws (a fact event, or a type no cluster raises) leaves the diagram as it was, so it is not a model change.

The exit code is the same as `--format=text` for the same inputs, so a CI gate can switch format without changing what it blocks on. The exit code always reflects the full IR diff, not the slice view. A real change to an element the model does not draw (a contract, entity, value object, or domain setting) still exits 1 or 3, even though the slice view prints `No model changes.`. So `No model changes.` means the model view found nothing to show, not that the diff is empty.

```
protean ir diff --left baseline.json --right current.json --format=event-model
```

**Shared types.** The text output lists each added, removed and changed [shared type](https://docs.proteanhq.com/dev/reference/ir-specification/#shared-types) under `Shared Types`. The JSON output holds them in `shared_types`. A changed option of a shared type also shows on each field that names that type in `shared_type`, unless the field sets that option itself. The shared type's `validators` and `error_messages` add to the field's own, so a changed validator also shows on a field that sets `validators`. A changed message shows on each field that does not set a message for the same key.

**Options**

| Option              | Description                                                                                                                                                                                                                                                                                                                                                                                                                                                                        | Default    |
| ------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------- |
| `--domain`, `-d`    | Domain module path                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |            |
| `--left`, `-l`      | Path to baseline IR JSON file                                                                                                                                                                                                                                                                                                                                                                                                                                                      |            |
| `--right`, `-r`     | Path to current IR JSON file                                                                                                                                                                                                                                                                                                                                                                                                                                                       |            |
| `--base`, `-b`      | Git commit/branch/tag for baseline                                                                                                                                                                                                                                                                                                                                                                                                                                                 |            |
| `--dir`             | Path to `.protean/` directory                                                                                                                                                                                                                                                                                                                                                                                                                                                      | `.protean` |
| `--format`, `-f`    | Output format: `text`, `json`, or `event-model`                                                                                                                                                                                                                                                                                                                                                                                                                                    | `text`     |
| `--current-version` | The version you are releasing, such as `2.3`. The removal of a deprecated element or field is safe when this version has reached its `removal` version, except for [the removals that stay breaking](https://docs.proteanhq.com/dev/guides/compatibility-checking/#removals-that-stay-breaking). Without the option, `deprecated` does not make the removal safe. See [Deprecation grace](https://docs.proteanhq.com/dev/reference/compatibility/#evolution-aware-classification). |            |

**Exit codes (CI-friendly)**

| Code | Meaning                                                                                                                                                       |
| ---- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 0    | No changes detected, breaking changes under `strictness = "warn"`, or checking turned off with `strictness = "off"`                                           |
| 1    | Breaking changes found                                                                                                                                        |
| 2    | Usage, load or config error: a bad option, an IR that does not load, or a malformed `.protean/config.toml`. The message goes to stderr and no diff is printed |
| 3    | Non-breaking changes only                                                                                                                                     |

The command checks its options before it reads `.protean/config.toml`, and it loads both sides before it acts on `strictness`. So a bad command line or an IR file that cannot be found or parsed exits 2 under every `strictness`, including `"off"`. Under `"off"` the comparison does not run. So the command exits 0 when the comparison is the only check that would catch the IR's fault, such as a malformed `deprecated` block.

**Avro compatibility verdict.** Alongside the breaking/safe classification, the diff reports an Avro-style verdict (`BACKWARD`, `FORWARD`, `FULL`, or `NONE`) matching the rules a schema registry applies to the Avro that `protean schema generate --format avro` emits:

| Verdict    | Meaning                                                                |
| ---------- | ---------------------------------------------------------------------- |
| `BACKWARD` | A consumer on the new schema can read data written with the old schema |
| `FORWARD`  | A consumer on the old schema can read data written with the new schema |
| `FULL`     | Both `BACKWARD` and `FORWARD`                                          |
| `NONE`     | Neither                                                                |

Adding or removing a field that has a default in its Avro schema is `FULL`. Adding a field that has none is not `BACKWARD`, unless an upcaster covers the version bump of its event. Removing one is not `FORWARD`, unless the left IR is older than schema v0.5.0 and the field is neither required nor an identifier. 0.18 gave that field the default `null`. These fields have none when they refuse `None`: a required field with no default, a list of child entities, an `auto()` or `timestamp()` field, and a field with a `default_factory`. The [Avro types and defaults](https://docs.proteanhq.com/dev/reference/cli/schema/#optional-fields) table lists each case. A type change is `NONE`. A declared rename with no other change to the field is `BACKWARD` (the emitted schema carries Avro `aliases`), or `FULL` when the old field had a default in its Avro schema. A declared rename of a field that also stops accepting `None` is `FORWARD` when the old field had a default in its Avro schema, and `NONE` when it had none. A collection field that keeps its name and stops accepting `None` while its items or values start to, or the reverse, is `NONE`. Visibility flips, moved Protobuf field numbers (`field_number_changed`), field checks, validators and invariants do not change Avro bytes, so the verdict ignores them. A public-to-internal flip, a moved field number, a stricter field check or an added invariant can still be breaking. The [compatibility reference](https://docs.proteanhq.com/dev/reference/compatibility/index.md) lists the elements each rule covers and the changes an upcaster makes safe. So the verdict can read `FULL` while the command exits 1. A changed stored name (`stored_name_changed`) lowers the verdict only when the field is also renamed, so it can leave the verdict `FULL` too.

Against an IR older than schema v0.5.0, the verdict compares the Avro type that each side's schema holds. On a domain whose `identity_type` is `integer`, 0.18 wrote the `id` that Protean adds as a `string`, and 0.19 writes it as a `long`. So an unchanged `id` gives the verdict `NONE`, with no breaking or safe change in the report. An unchanged `dict[str, int]` field gives `NONE` too, because 0.18 wrote its values as `string`. An unchanged `datetime` or `list[datetime]` field also gives `NONE`, because 0.18 wrote each `datetime` there as a `long`. An auto-increment identifier from 0.18 that becomes an `int` identifier is a breaking `field_type_changed` with the verdict `FULL`, because both schemas hold a `long`. 0.18 also gave every field that is neither required nor an identifier a `null` branch and the default `null`. So an unchanged `count: int = 0` or list of child entities, which has no `null` branch from 0.19, gives `FORWARD` and is listed in `avro_type_changes`.

When only the right IR is older than v0.5.0, `protean schema generate --ir` gives a `null` branch to each field of that IR that is not required, is not an identifier and is not a list of child entities. So an unchanged `count: int = 0` gives `BACKWARD` and is listed in `avro_type_changes`.

One rule is **Protean-specific**: an upcaster that covers the version bump makes an otherwise-incompatible change `BACKWARD`, because Protean rewrites old payloads to the new shape at read time. A plain schema registry has no knowledge of upcasters and would still report the underlying change (e.g. `NONE` for a type change), so this clause reflects what *Protean* can decode, not what a registry alone would conclude.

The top-level verdict is the domain-wide intersection (the conservative worst case). In `--format json`, the `compatibility` block also carries `avro_verdicts` (a per-element breakdown, since Avro compatibility is per-subject), the full classified report, and `avro_type_changes`. When the left IR is older than schema v0.5.0 and the right IR is not, `avro_type_changes` lists each field whose Avro type or `null` branch changed in a way the classified report does not list. When only the right IR is older, it lists each field whose own `null` branch, or that of its items or values, changed. For any other pair of IRs, it is empty. The verdict covers the classified schema changes and `avro_type_changes`; it is informational. The exit code is still governed by `[compatibility] strictness` and the breaking-change classification.

`protean ir diff` reads its settings from `.protean/config.toml`. See [Compatibility Checking](https://docs.proteanhq.com/dev/guides/compatibility-checking/index.md) for configuration details.

## `protean ir check`

Check whether the materialized IR matches the live domain.

```
protean ir check --domain my_app.domain
protean ir check --domain my_app.domain --format json
```

**Options**

| Option           | Description                                                                                                                                                                    | Default    |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------- |
| `--domain`, `-d` | Path to the domain module (e.g. `my_app.domain`). Uses the same [domain discovery](https://docs.proteanhq.com/dev/reference/cli/project/discovery/index.md) as other commands. | `.`        |
| `--dir`          | Path to `.protean/` directory                                                                                                                                                  | `.protean` |
| `--format`, `-f` | Output format: `text` or `json`                                                                                                                                                | `text`     |

**Exit codes**

| Code | Meaning                                                                     |
| ---- | --------------------------------------------------------------------------- |
| 0    | IR is fresh (matches live domain)                                           |
| 1    | IR is stale (domain has changed), or `--format` is not one of its values    |
| 2    | No materialized IR found                                                    |
| 3    | Schema version mismatch (baseline built against a different schema version) |

A version mismatch (code 3) means the stored baseline's `ir_version` differs from the current schema version, so its checksum is not comparable. The `json` output reports `stored_version` and `current_version`. Regenerate the baseline against the current schema to clear the version mismatch.

## Programmatic access

In Python code, call `domain.to_ir()` directly:

```
domain.init()
ir = domain.to_ir()
```

The returned dict is identical to the JSON output. See [Inspecting the IR](https://docs.proteanhq.com/dev/guides/compose-a-domain/inspecting-the-ir/index.md) for usage examples.
