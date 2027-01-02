# Compatibility checking

Protean's IR (Intermediate Representation) tooling helps you detect breaking changes to your domain model before they reach production. This guide walks you through setting up the `.protean/` directory, configuring pre-commit hooks, and adding compatibility checks to CI.

For the classification rules that determine what counts as a breaking change, see the [Compatibility Reference](https://docs.proteanhq.com/dev/reference/compatibility/index.md).

______________________________________________________________________

## Step 1: Materialize the IR baseline

The `.protean/` directory holds your materialized IR snapshot. The baseline that changes are compared against. The easiest way to create it is with the pre-commit hook's `--fix` flag (see [Step 3](#step-3-add-pre-commit-hooks)), which auto-creates the directory and generates the IR on every commit.

To generate the baseline manually, use `--canonical` so the snapshot omits the volatile `generated_at` timestamp:

```
protean ir show --domain myapp.domain --canonical > .protean/ir.json
```

Commit `.protean/ir.json` to version control. It serves as the baseline for detecting changes between releases. Without the materialization timestamp, a regenerated canonical baseline produces a git diff **only** when the domain contract actually changes. Your baseline diffs stay reviewable and carry no per-file timestamp changes. The `--fix` staleness hook writes the same canonical output.

### Multi-domain projects

Projects with multiple bounded contexts use a subdirectory per domain:

```
.protean/
├── config.toml             # Shared configuration (includes [domains] table)
├── identity/
│   └── ir.json
├── catalogue/
│   └── ir.json
└── ordering/
    └── ir.json
```

Configure the `[domains]` table in `.protean/config.toml`:

```
[domains]
identity = "identity.domain"
catalogue = "catalogue.domain"
ordering = "ordering.domain"
```

______________________________________________________________________

## Step 2: Configure strictness

Create `.protean/config.toml` and set `strictness` to `"strict"`, `"warn"` or `"off"`:

```
[compatibility]
strictness = "strict"
```

The [config reference](https://docs.proteanhq.com/dev/reference/compatibility/#proteanconfigtoml-reference) states what each value does, the other keys, and the defaults that apply when the file is absent.

______________________________________________________________________

## Step 3: Add pre-commit hooks

Protean ships two [pre-commit](https://pre-commit.com/) hooks. Add them to your project's `.pre-commit-config.yaml`:

```
repos:
  - repo: local
    hooks:
      - id: protean-check-staleness
        name: Check IR staleness
        entry: uv run protean-check-staleness --domain=myapp.domain
        language: system
        pass_filenames: false
        always_run: true
      - id: protean-check-compat
        name: Check IR compatibility
        entry: uv run protean-check-compat --domain=myapp.domain
        language: system
        pass_filenames: false
        always_run: true
```

Why `repo: local`?

Protean hooks call `derive_domain()` which imports your application's domain modules. A remote `repo:` installs hooks in an isolated virtualenv that does not have access to your source code, so the import will fail. Using `repo: local` with `language: system` runs the hook in the caller's environment. Prefix the `entry` with `uv run` (or activate your virtualenv) to ensure the hook executes inside your project's environment where your code is importable.

### `protean-check-staleness`

Blocks the commit if `.protean/ir.json` is out of date.

Without `--fix`, a stale check prints the mismatch and suggests a manual regeneration command. With `--fix`, the hook regenerates the IR, stages the file with `git add`, and exits 0, allowing the commit to proceed.

`--fix` writes the **canonical** baseline (sorted keys, no volatile `generated_at`), byte-identical to `protean ir show --canonical`. So it is safe to use `--fix` alongside a committed canonical baseline. Both hold the same canonical output, so a regeneration produces a diff only when the domain contract actually changes.

```
# Auto-fix mode -- never blocks on stale IR
repos:
  - repo: local
    hooks:
      - id: protean-check-staleness
        name: Check IR staleness
        entry: uv run protean-check-staleness --domain=myapp.domain --fix
        language: system
        pass_filenames: false
        always_run: true
```

#### The `IR_STALE` diagnostic

`protean.ir.staleness.staleness_diagnostic()` turns a stale `StalenessResult` into a coded diagnostic in Protean's shared shape. Alongside the stable code, rationale, and prose fix, the `IR_STALE` diagnostic names the command that clears it, its **resolving operation** (the `rule` and `suggestion` text is abbreviated below):

```
{
  "code": "IR_STALE",
  "category": "versioning",
  "level": "warning",
  "element": "myapp.domain",
  "message": "Materialized IR for myapp.domain is stale. The domain has changed since it was last generated.",
  "rule": { "rationale": "...", "fix": "Regenerate the baseline with `protean-check-staleness --fix` ..." },
  "suggestion": "Regenerate the baseline with `protean-check-staleness --fix` ...",
  "resolving_operation": {
    "command": "protean-check-staleness",
    "args": ["--fix"],
    "display": "protean-check-staleness --fix"
  }
}
```

`resolving_operation` is the structured form an agent runs directly: `command` plus `args`, with the agent supplying its own `--domain`/`--dir` context. Its `display` field holds the same command as a human would read it. Running it regenerates the baseline and clears the diagnostic. When no command resolves the failure, the diagnostic omits the field and you follow the prose fix.

### `protean-check-compat`

Blocks the commit if breaking IR changes are detected against the baseline in `HEAD`. To let it pass the removal of a deprecated element, see [Remove a deprecated element or field](#remove-a-deprecated-element-or-field).

### Multi-domain support

When your `config.toml` has a `[domains]` table, omit the `--domain` argument. Both hooks iterate over all configured domains automatically:

```
# No --domain needed -- reads [domains] from .protean/config.toml
repos:
  - repo: local
    hooks:
      - id: protean-check-staleness
        name: Check IR staleness
        entry: uv run protean-check-staleness --fix
        language: system
        pass_filenames: false
        always_run: true
      - id: protean-check-compat
        name: Check IR compatibility
        entry: uv run protean-check-compat
        language: system
        pass_filenames: false
        always_run: true
```

Each domain's IR is checked against its own subdirectory (`.protean/<name>/ir.json`). The hooks exit non-zero if *any* domain fails its check.

______________________________________________________________________

## Step 4: Add CI checks

### GitHub Actions

Add a compatibility check step to your CI workflow:

```
- name: Check IR compatibility
  run: |
    protean ir diff --domain myapp.domain --base origin/main
```

The command exits with code 1 on breaking changes, which fails the CI step. It exits 3 when it finds only non-breaking changes, which also fails the step. If safe changes should pass, allow exit code 3.

### pytest warning filters

To turn Protean deprecation warnings into test failures, add the filter in [Enforce it in CI](https://docs.proteanhq.com/dev/reference/versioning-policy/#enforce-it-in-ci).

______________________________________________________________________

## Remove a deprecated element or field

An element or field declared with `deprecated={"since": "2.0", "removal": "2.3"}` may be removed in release 2.3. The checks use `deprecated` to rate the removal as safe only when you tell them which version you are releasing. To remove the element or field:

1. Delete the element or field. When you delete an aggregate or a projection, check that each entity, value object, command, event and database model you delete with it has its own `deprecated`. When you delete a child entity, check that the field that holds it has its own `deprecated` too.

1. Add `--current-version` to the hook's `entry` in `.pre-commit-config.yaml`:

   ```
   - id: protean-check-compat
     name: Check IR compatibility
     entry: uv run protean-check-compat --domain=myapp.domain --current-version=2.3
     language: system
     pass_filenames: false
     always_run: true
   ```

   When the project has a `[domains]` table, leave `--domain` out of the `entry`. The hook then checks every domain in the table with this version.

1. Add the same option to the CI step. A safe removal exits 3, so the step has to accept that code:

   ```
   - name: Check IR compatibility
     run: |
       protean ir diff --domain myapp.domain --base origin/main \
         --current-version 2.3 || [ $? -eq 3 ]
   ```

1. Update the version in both places when you start work on the next release.

To check the removal on the command line first:

```
protean ir diff --domain myapp.domain --base HEAD --current-version 2.3
```

The reference describes [how the two versions are compared](https://docs.proteanhq.com/dev/reference/compatibility/#evolution-aware-classification).

### Removals that stay breaking

After the version is reached, these changes are still breaking:

- **An event field that moves a Protobuf number**: The check reports `field_number_changed` when a field that sorts after the removed one gets another number. Bump the event's `__version__` and register an upcaster.
- **A field that holds a value object you keep**: When the value object has no `part_of` and no other field places it in the cluster, it moves to another section of the IR. The check reports `element_removed` for the value object.
- **A deprecated element that you move**: The check reports `element_removed` when the element moves to another aggregate or projection.
- **A database model that sets a stored name**: The check reports `stored_name_changed` when the table or a column gets another name without the model, such as when the model's `schema_name` differs from the default table name. Set the same name in another database model of the element, or rename the table or column in a database migration.
- **A child with no `deprecated` of its own**: The check reports `element_removed` for each one you delete with its aggregate or projection.
- **A field that holds a deleted child entity**: The entity's `deprecated` does not cover the field. The check reports `field_removed` for a field with no `deprecated` of its own, unless the field is declared on an event-sourced aggregate that lists it in `reserved`.

To ship one of them, see [Landing a deliberate breaking change](#landing-a-deliberate-breaking-change).

### Stored events of a removed event class

The check rates the removal of a deprecated event as safe without looking at the event store. A load of an event-sourced aggregate raises `DeserializationError` when it reads a stored event of the deleted class. A load that starts from a snapshot reads only the events after the snapshot. Any other load of the latest version reads the whole stream. Keep the class and its `@apply` handler while any stream holds such an event.

______________________________________________________________________

## Landing a deliberate breaking change

You may decide to ship a change that the check reports as breaking. One example is an event change that `protean ir diff` reports as `field_number_changed` when no consumer reads the event through the generated `.proto` files. Protean stores events as JSON, so only those consumers depend on the numbers. To land it:

1. Refresh the baseline so `.protean/ir.json` holds the change, with the `--fix` staleness hook or by hand:

   ```
   protean ir show --domain myapp.domain --canonical > .protean/ir.json
   ```

1. Commit the change and the refreshed `.protean/ir.json` together, skipping the compatibility hook for this one commit:

   ```
   SKIP=protean-check-compat git commit -m "Rename PointsEarned.amount to points"
   ```

1. Open the pull request. The `protean ir diff --base origin/main` CI step fails on it, because `origin/main` still holds the old IR. The reviewer reads the reported change and accepts that failure for this pull request.

1. Merge the pull request. The baseline at `HEAD` now holds the change, so later commits pass the hook and the CI step.

______________________________________________________________________

## Using the CLI

### `protean ir check`

Compare the live domain against the materialized IR:

```
protean ir check --domain myapp.domain
```

The CLI reference lists the [exit codes](https://docs.proteanhq.com/dev/reference/cli/ir/#protean-ir-check).

### `protean ir diff`

Compare two IR snapshots with full breaking-change classification:

```
# Auto-baseline: compare live domain against .protean/ir.json
protean ir diff --domain myapp.domain

# Compare against a specific git commit
protean ir diff --domain myapp.domain --base HEAD

# Compare two explicit files
protean ir diff --left baseline.json --right current.json

# Rate the removal of deprecated elements and fields for release 2.3
protean ir diff --domain myapp.domain --base HEAD --current-version 2.3
```

The CLI reference lists the [exit codes](https://docs.proteanhq.com/dev/reference/cli/ir/#protean-ir-diff), including how `strictness` changes them. The command also prints an Avro compatibility verdict, and the same section defines each verdict.

#### Rename a field of a saved aggregate, entity or projection

A repository reads each saved record by its stored names. When you rename a field that has a column, the column gets the new name too, unless a database model keeps the old one. When the column changes, `protean ir diff` reports a breaking `stored_name_changed` for a field with `renamed_from`. Without `renamed_from`, the command reports a breaking `field_removed` when no database model keeps a column of the field. When a database model keeps one and another column of the field changes, the command reports a breaking `stored_name_changed`. That happens when the element has two database models and only one keeps the old name, or when a model keeps only some columns of a value object field.

You can clear a reported `stored_name_changed` in one of two ways:

- **Keep the old column.** Give the renamed field its old stored name in every [database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/#renaming-a-stored-column) of the element. The command then reports a safe `field_renamed`. It can still report a breaking `stored_name_changed` for a database model that only one IR holds, because it compares that model with the field's [default stored name](https://docs.proteanhq.com/dev/reference/compatibility/#stored-names) in the other IR. That can happen when you remove a database model or rename its class. It can also happen when you add one and the baseline stored the old field under another name than its default.
- **Move the data.** Rename the column in a database migration, and [land the change as a deliberate break](#landing-a-deliberate-breaking-change).

A new `schema_name` on a database model gives the table a new name, and the command reports it as `stored_name_changed` too.

#### Stop a field from accepting `None`

When you change a field from `str | None` to `str`, a stored record or message that holds `None` no longer loads. The command reports a breaking `field_made_non_nullable`. It reports no `None` change for a [`@computed`](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#computed-fields) field, because a load ignores the stored value.

A field declared as `note: str` has a `min_length` of 1. So a change from `note: str | None` to `note: str` also reports a breaking `field_check_tightened` on an aggregate, an entity, a value object or an event. The [field check rules](https://docs.proteanhq.com/dev/reference/compatibility/#field-checks-validators-and-invariants) list the other declarations that have this `min_length`.

Fill the empty values in stored records before you deploy. For an event, bump `__version__` and [register an upcaster](https://docs.proteanhq.com/dev/guides/evolving-events/#bump-the-version-and-write-upcasters) that gives the field a value.

#### Make a field check stricter or add an invariant

Protean runs field checks and `@invariant.post` methods again when it loads a stored record. When you lower a `max_length`, remove a value from `choices` or add an `@invariant.post` method, a stored record that breaks the new rule no longer loads. On an aggregate, an entity or a value object, the command reports a breaking `field_check_tightened`, `field_validator_changed`, `invariant_added` or `invariant_changed`. The command does not report a stricter field check on a projection, although a stored projection record that breaks the check no longer loads.

1. Find the stored records that break the new rule.
1. Correct them with a data migration before you deploy.
1. [Land the change](#landing-a-deliberate-breaking-change).

For an event, bump `__version__` and [register an upcaster](https://docs.proteanhq.com/dev/guides/evolving-events/#bump-the-version-and-write-upcasters) that turns each old value into one the new rule accepts.

The data of an event-sourced aggregate is in its events. When you make one of its field checks stricter, bump each event that carries a value for the field, and register an upcaster that corrects the value. The command still reports the change on the aggregate as breaking, so land it as a deliberate break.

You cannot bump the `__version__` of a fact event, so no upcaster can correct its stored payloads. A fact event copies some checks of the aggregate, such as the `min_length` of a string field. A stored fact event that breaks a copied check no longer loads. Keep the old check while a handler or a projection rebuild still reads those events.

The reference lists [which changes count as stricter](https://docs.proteanhq.com/dev/reference/compatibility/#field-checks-validators-and-invariants).

#### Compare with a baseline from an older Protean

A baseline from before IR schema v0.5.0 holds no stored names, so the command cannot report a changed column against it. The command compares no validators against it either. On an aggregate, an entity, a value object or an event, a length, bound, `pattern`, `choices` or `unique` that the old baseline does not record counts as a stricter check. An example is the `max_length` of 36 on an `auto()` identifier that the old baseline records with the type `Identifier`. The exception is an identifier that the old baseline records with the type `Auto`, such as the `id` that Protean adds. Its `max_length` of 36 does not count when the old baseline's domain has the `identity_type` `string` and the `identity_strategy` `uuid`, and the baseline records no `increment` and no `default` on the field. Regenerate the baseline before you rename a field or change a field check. The reference lists [what the command compares with an older IR](https://docs.proteanhq.com/dev/reference/compatibility/#comparing-with-an-older-ir).

For the full CLI reference, see [`protean ir`](https://docs.proteanhq.com/dev/reference/cli/ir/index.md).

______________________________________________________________________

See also

- [Compatibility Reference](https://docs.proteanhq.com/dev/reference/compatibility/index.md): Breaking change rules, deprecation lifecycle, and config key reference.
- [`protean ir` CLI Reference](https://docs.proteanhq.com/dev/reference/cli/ir/index.md): Full CLI command documentation.
- [ADR-0004](https://docs.proteanhq.com/dev/adr/0004-release-workflow-and-breaking-change-policy/index.md): Release workflow and breaking change policy.
