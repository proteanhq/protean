# `protean add`

The `protean add` command scaffolds a new element slice into your project. It computes a change plan and, by default, writes the files. Pass `--dry-run` to preview the plan without writing anything.

Apply is create-only: it never overwrites an existing file. If any target already exists, or a write fails partway, `add` exits `1`. On a partway failure it rolls back what it wrote, and names anything it could not remove.

## Usage

```
protean add [OPTIONS] ELEMENT_TYPE NAME
```

## Arguments

| Argument       | Description                                        | Default | Required |
| -------------- | -------------------------------------------------- | ------- | -------- |
| `ELEMENT_TYPE` | The element type to add. Only `aggregate` for now. | None    | Yes      |
| `NAME`         | The aggregate name, e.g. `Order`.                  | None    | Yes      |

## Options

- `--path`, `-p`: Project directory to plan against. Defaults to the current directory.
- `--dry-run`: Preview the plan without writing anything.
- `--apply`: Write the plan to disk. This is the default, so the flag is only useful to be explicit. It cannot be combined with `--dry-run`.
- `--help`: Show the help message and exit.

## What it plans

For `aggregate`, `add` plans one complete vertical slice under `src/<package>/<slug>/`, one concept per module:

- `__init__.py`: a docstring only, so the package initializer stays side-effect free (see [ADR-0030](https://docs.proteanhq.com/dev/adr/0030-canonical-project-layout/index.md)).
- `identity.py`: the aggregate's shared identity type, `<Name>Id`, which follows the project's [`identity_type`](#the-identity-type). The aggregate, the event, the projection and the command handler import it.
- `aggregate_base.py`: the generated base, `class <Name>Base(Aggregate, abstract=True)`, carrying the identifier `<slug>_id: <Name>Id = auto(identifier=True)`, the other fields and a `create` factory that raises the created event.
- `aggregate.py`: the hand-owned subclass, `class <Name>(<Name>Base)`, where you add invariants and behavior.
- `commands.py`: the `Create<Name>` command, `class Create<Name>(Command, part_of="<Name>")`.
- `events.py`: the `<Name>Created` event, `class <Name>Created(Event, part_of="<Name>")`.
- `command_handlers.py`: the handler that creates the aggregate and adds it to its repository, `class <Name>CommandHandler(CommandHandler, part_of="<Name>")`.
- `projection.py`: a `<Name>Summary` read-model projection, `class <Name>Summary(Projection)`.
- `projectors.py`: the projector that builds `<Name>Summary` from `<Name>Created`, `class <Name>Projector(Projector, projector_for=<Name>Summary, aggregates=[<Name>])`.

Each class names its kind through a base class from `protean`, except the hand-owned aggregate, which inherits its kind from `<Name>Base`. A class with options sets them as class keywords. No generated module imports the domain. `domain.init()` registers each class because the class sits in the domain's folder (see [ADR-0051](https://docs.proteanhq.com/dev/adr/0051-declare-an-element-with-a-class-statement/index.md)). The handler and the projector reach the repository through `current_domain`.

The projector consumes the created event, so the applied slice passes `protean verify` (an event with no consumer would trip the framework's `UNHANDLED_EVENT` check). The slice sits exactly one directory below the domain root, so `domain.init(traverse=True)` discovers and registers it.

### The identity type

`add` reads `identity_type` and `identity_strategy` from the project's [configuration](https://docs.proteanhq.com/dev/reference/configuration/index.md), and applies `PROTEAN_ENV`. A project with no config file takes the defaults, `string` and `uuid`. `add` does not import the domain, so it does not see a setting that `domain.py` makes, such as `domain.config["identity_type"] = "integer"`. Put both settings in the configuration file.

| `identity_type` | `identity.py`               | Projection key                          |
| --------------- | --------------------------- | --------------------------------------- |
| `string`        | `type <Name>Id = str`       | `field(identifier=True, max_length=36)` |
| `integer`       | `type <Name>Id = int`       | `field(identifier=True)`                |
| `uuid`          | `type <Name>Id = uuid.UUID` | `field(identifier=True)`                |

### The generation-gap seam

The aggregate is split across two files so a later re-run of `add` cannot clobber your own code (see [ADR-0035](https://docs.proteanhq.com/dev/adr/0035-generation-gap-seam/index.md)). The generated base (`aggregate_base.py`) holds the structure and wiring, and `add` marks it `generated`. The hand-owned subclass (`aggregate.py`) holds your invariants and behavior, and `add` writes it once and never overwrites it. Every planned file records an `ownership` marker, `generated` or `hand_owned`. The preview shows the marker next to each path (as `generated` or `hand-owned`), so you can see which files a re-run would refresh and which it would leave alone. `add` writes the plan today, but its applier only creates files: it stops when any planned file already exists, and it does not read the marker. An applier that honors the marker on a re-run comes in a later release.

## How the name is used

`add` splits `NAME` into words on underscores and on case changes, then builds two names from those words. The class name is the PascalCase join. The slug (the directory name, the local variable, and the id-field prefix) is the snake_case join. So `OrderItem`, `orderItem` and `order_item` all plan the same slice: `class OrderItem` in `src/<package>/order_item/`.

A run of capitals counts as one word, so `HTTPServer` stays `HTTPServer` and its slug is `http_server`.

The project is resolved from `src/<package>/domain.py`. `add` takes the package name from the folder that holds the file. It reads the file without importing it, and it refuses a file that constructs no `Domain`.

## Examples

Write the `Order` aggregate slice into the current project:

```
protean add aggregate Order
```

Preview the plan first, without writing anything:

```
protean add aggregate Order --dry-run
```

Point at another project directory:

```
protean add aggregate Order --path ./my-project
```

## Exit codes

- `0`: the slice was applied (or, with `--dry-run`, the plan was printed).
- `1`: an apply failure. Either a target file already exists (`add` refuses to overwrite it), or a write failed partway. On a partway failure the applier rolls back what it wrote; if it cannot remove something (a permission error, say) the error names what is left on disk. To re-apply into a project that already has the slice, remove the existing files first.
- `2`: a usage error. Any of:
- `--dry-run` and `--apply` together (they contradict each other);
- an unsupported element type (only `aggregate` is supported today);
- an invalid name. It is invalid if it is not a Python identifier, if it has no words in it (`_`), or if the class name and slug it derives are a Python keyword or not valid Python names. Each of those would produce a slice that does not compile;
- a project the planner could not resolve: no `src/` directory, no `src/<package>/domain.py`, more than one such file, a `domain.py` that does not parse, or a `domain.py` that constructs no `Domain`;
- an identity configuration the generator cannot use, as [the refusals below](#what-the-slice-generator-refuses) list.

## Apply is create-only and all-or-nothing

`add` only creates files; it never edits an existing one. Before writing, it checks every target: if any already exists, it writes nothing and exits `1`, rather than overwrite your code. One file can come before these checks. When `add` writes two or more files and the resolved project path has no cased letter, such as `/1/2`, `add` looks in that path for an entry (a file, a directory or a symlink) with an ASCII name that has a letter. The search skips names that start with `.CaseProbe-`. When `add` cannot list the path, or reads no such entry, it creates a temporary `.CaseProbe-` file. It checks whether the filesystem folds case and removes the file before the checks. If a write fails partway through, `add` deletes the files it wrote and removes the directories it created, then exits `1`. Removal is best-effort: if it cannot remove something (a permission error, say), the error names what is left on disk. So after a successful `add`, `protean verify` is green; a failed one rolls back what it wrote, and tells you if anything remained.

## What the slice generator refuses

`add` builds the slice through a slice generator that renders a slice-shaped IR fragment (ADR-0041) into the vertical slice: the aggregate, its command, event, command handler, projection and projector. When you leave the read side out, the generator derives the default projection and projector from the event, so the slice still passes `protean verify`.

The generator refuses a fragment it cannot render correctly, and `add` reports each refusal as a usage error (exit `2`). It refuses:

**Names it cannot use.**

- An element name, field name, derived slug or package that is not a string, or is a string that is not a usable Python name.
- Two of the slice's classes sharing a name, counting the read side the generator derives.
- A name that collides with a symbol imported by a module that carries it, or with a local the generated methods read back. A command named `Command` or an aggregate named `CommandHandler` is refused this way.
- A slug of `repo` or `current_domain`, which the generated handler and projector use as names.
- A field name the framework or the generated code already uses. A field with a `max_length` cannot take a name its own class body reads, such as `field`.

**Fields it cannot render.**

- An unsupported field type.
- A field whose `kind` and `type` do not pair the way ADR-0041 pairs them.
- A `max_length` that is not a positive integer, or a `max_length` on a type that takes no bound.
- A field whose required flag is not the one ADR-0041 gives it. Every authored field is required; the projection's key is not.

**An identity that does not line up.**

- An aggregate that declares `id`. The generator writes the identifier as `<slug>_id`.
- An aggregate that declares `<slug>_id`, for the same reason.
- An event whose `<slug>_id`, or a projection whose key, has a type other than `String`, on every `identity_type`. The generator writes the field as `<Name>Id`.
- An event whose `<slug>_id`, or a projection whose key, has a `max_length` below 36 on a `string` domain. A longer `max_length` is kept.
- A `max_length` on either of those fields on an `integer` or `uuid` domain.
- An identity key marked outside a projection.
- A project with `identity_strategy = "function"` and `identity_type = "string"`. Only you know how long the function's identities are, so write the slice by hand and state the identifier's `max_length`.
- A project whose configuration does not load, or that sets an unknown `identity_type` or `identity_strategy`.

**A write and read side that do not agree.**

- A command whose fields are not the aggregate's.
- An event that carries a non-id field the aggregate does not declare.
- A field the aggregate shares with the command or the event, declared in a different shape on each. The generated code reads each of those off the other and copies the value across unchanged, so the shapes have to match.
- An explicit projection that is not keyed on the event's reference field, or that carries a field the event does not.

### Promoting a parsed model through the same generator

`SliceFragment.from_mapping` reads the nested mapping the `protean new --from-model` parser returns, so a parsed text event model promotes through this same generator. At every level of that mapping, down to the keys of a field entry, `SliceFragment.from_mapping` refuses an unreadable key. It does not drop the key or read it as a different name.

`SliceFragment` takes an optional `slug`, so a caller that has already normalized the aggregate name passes the slug it computed.

The parser derives the aggregate's slug from the normalized class name in the fragment. The generator derives the same slug from that class name. The parser rejects the few aggregate names whose class-name slug differs from the slug `add` derives from the authored name. For example, `aB` gives the class `AB` with the slug `ab`, while `add aB` gives `a_b`. The same name therefore gives the same slice, whichever surface authored it.
