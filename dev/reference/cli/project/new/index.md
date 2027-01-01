# `protean new`

The `protean new` command initializes a new project with a given name.

## Usage

```
protean new [OPTIONS] PROJECT_NAME
```

The command needs the `scaffold` extra: `pip install "protean[scaffold]"`. Without it, the command prints the install command and exits with a non-zero code.

## Arguments

| Argument       | Description             | Default | Required |
| -------------- | ----------------------- | ------- | -------- |
| `PROJECT_NAME` | Name of the new project | None    | Yes      |

The project name is also the name of the directory the command creates. So the name has to be a single directory segment: not empty, not `.` or `..`, and without `<>:"/\|?*` or whitespace. Anything else is rejected before a single file is touched.

## Options

- `--output-dir`, `-o`: Specifies the directory where the project should be created. If not provided, the current directory is used.

Note

Throws an error if the output directory is not found or not empty. Combine with `--force` to overwrite existing directory.

- `--data`, `-d`: Accepts one or more key-value pairs to be included in the project's configuration. Available configuration options include:

  - `author_name`: Project author name
  - `author_email`: Project author email
  - `short_description`: Brief project description
  - `database`: Database choice (`memory`, `postgresql`, `sqlite`, `mssql`, `elasticsearch`)
  - `event_store`: Event store choice (`memory`, `message-db`, `sql`). The command lets you pick `sql` only when `database` is `sqlite` or `postgresql`, and rejects `-d event_store=sql` with any other database. The error names the two databases the `sql` store runs on. The `sql` store keeps its tables in the project's own database.
  - `broker`: Message broker choice (`inline`, `redis`, `redis-pubsub`)
  - `cache`: Cache choice (`memory`, `redis`)
  - `include_example`: Include example domain code (`true`/`false`)

- `--defaults`: Use default values for all prompts without interaction

- `--skip-setup`: Skip running setup commands (useful for testing)

- `--from-model`: Path to a text event-model file. Builds the whole project from the model and verifies it in one step (see [Building from a model](#building-from-a-model) below). This is its own pipeline: it ignores `--data`, `--dry-run`, and `--skip-setup`, and always creates the project with the example slice off. It does honour `--force`, which clears an existing target the same way a plain `protean new` does.

- `--help`: Shows the help message and exits.

### Behavior Modifiers

- `--dry-run`: Prints the project-relative path of every file the command would create, one per line, and writes nothing. An empty folder the command would create is listed with a trailing `/`. The target directory is left alone whether or not it already has files in it, and `--force` does not clear it under a dry run.
- `--force`, `-f`: Forces the command to run even if it would overwrite existing files. The target directory has to be inside the output directory. If `<output-dir>/<name>` is a symlink whose resolved path is not directly inside the output directory, the command refuses to run, so it never clears files outside the output directory. A symlink to a sibling directory inside the output directory is accepted, and `--force` clears that sibling's files.

## Generated Project Structure

The command creates a complete project structure with the following components:

### Root Files

- `pyproject.toml`: Python project configuration with uv
- `README.md`: Project documentation
- `AGENTS.md`: Guidance for an agent working on the project, inside a managed block. This is the dx-managed form, the same file `protean dx install` writes. It composes the packaged pack guidance with the error-level Protean diagnostic rules. [`protean dx`](https://docs.proteanhq.com/dev/reference/cli/project/dx/index.md) writes and maintains `AGENTS.md`. After you upgrade Protean, refresh it with `protean dx refresh`.
- `CLAUDE.md`: A one-line bridge (`@AGENTS.md`) that tells Claude to read the `AGENTS.md` guidance. Also maintained by `protean dx`.
- `Makefile`: Common development tasks
- `migrations/`: The schema migrations folder. Only a project on the `postgresql`, `sqlite` or `mssql` database gets it. See [Schema migrations](#schema-migrations).
- `.gitignore`: Git ignore patterns
- `.pre-commit-config.yaml`: Pre-commit hooks configuration
- `.env.example`: Environment variables template
- `.dockerignore`: Docker ignore patterns
- `.protean/dx-state.json`: Records the managed files `protean dx` wrote (`AGENTS.md`, `CLAUDE.md`) and the pack version, so `protean dx check` and `refresh` can verify and update them.

### Docker Configuration

- `Dockerfile`: Production Docker image
- `Dockerfile.dev`: Development Docker image
- `docker-compose.yml`: Base docker-compose configuration
- `docker-compose.override.yml`: Local development overrides
- `docker-compose.prod.yml`: Production configuration
- `nginx.conf`: Nginx configuration for production

### Activation Scripts

The `scripts/` directory contains virtual environment activation scripts for different shells:

- `scripts/activate.sh`: Bash/Zsh activation
- `scripts/activate.fish`: Fish shell activation
- `scripts/activate.bat`: Windows batch activation

### Source Code Structure

The generated structure follows the [Organize by Domain Concept](https://docs.proteanhq.com/dev/patterns/organize-by-domain-concept/index.md) pattern. The folder tree is organized around **what the system does** (domain concepts), not around technical layers. Protean's base classes carry architectural metadata (which layer, which side), so the folder structure doesn't need to repeat it.

```
src/
└── <package_name>/
    ├── __init__.py
    ├── domain.py          # Domain initialization
    ├── domain.toml        # Domain configuration
    ├── shared/            # Shared domain vocabulary and utilities
    │   ├── __init__.py
    │   ├── logging.py     # Structured logging setup
    │   ├── exceptions.py  # Domain exceptions
    │   └── value_objects.py
    └── example/           # Optional example aggregate
        ├── __init__.py
        ├── identity.py        # ExampleId, the example's identity type
        ├── aggregate.py       # Example aggregate with a create() factory
        ├── commands.py        # CreateExample
        ├── command_handlers.py
        ├── events.py          # ExampleCreated
        ├── projection.py      # ExampleSummary read model
        └── projectors.py      # Builds ExampleSummary from ExampleCreated
```

The example is a minimal walking skeleton. One command creates the aggregate, the aggregate raises one event, and a projector turns that event into one read model. The example shows the write path and the read path end to end with nothing to trim before you start. Once you have your own aggregates, delete the `example/` folder (or pass `--data include_example=false`).

Key structural decisions:

- **Aggregates are top-level folders**: Each aggregate (`example/`) is a name someone in the business would recognize.
- **Projections live with the aggregate that sources them**: `projection.py` (the read model) and `projectors.py` (the code that keeps it current) are in `example/`. As projections grow to span aggregates, lift them into a domain-level `projections/` folder.
- **Shared vocabulary has its own folder**: Cross-aggregate value objects and utilities live in `shared/`.
- **`domain.py` and `domain.toml` are front matter**: A newcomer sees what this bounded context is and how it's configured immediately.

As your domain grows, add new aggregates as peer folders alongside `example/`. See the [Organize by Domain Concept](https://docs.proteanhq.com/dev/patterns/organize-by-domain-concept/index.md) pattern for guidance on evolving this structure, including colocating commands with their handlers in capability files.

### Test Structure

```
tests/
├── README.md
└── <package_name>/
    ├── conftest.py         # Sets up the domain with DomainFixture
    ├── test_smoke.py       # Always generated: asserts the domain boots
    ├── domain/            # Domain logic tests
    │   └── __init__.py
    ├── application/       # Application layer tests
    │   ├── __init__.py
    │   └── test_example.py   # Write- and read-path tests for the example
    └── integration/       # Integration tests
        └── __init__.py
```

Every project gets `test_smoke.py`, which asserts the domain boots, so `pytest` collects and passes at least one test even when you opt out of the example. With the example included, two more tests ship: one drives the command/event write path, the other asserts the projection reflects the created aggregate. `pytest` runs green on a fresh project, so you have a working test to copy from on day one.

### CI/CD Configuration

- `.github/workflows/ci.yml`: GitHub Actions CI pipeline

### Schema migrations

A project on the `postgresql`, `sqlite` or `mssql` database starts with three additions for schema migrations:

- The `migrations/` folder. It holds the same files [`protean db init`](https://docs.proteanhq.com/dev/reference/cli/data/database/#protean-db-init) writes from the project root, for the `default` provider. `migrations/versions/` is empty: writing the first migration compares the models with a running database, so `protean new` leaves that step to you.
- Three `Makefile` targets: `make db-migrate m="message"` writes a migration, `make db-upgrade` applies the migrations and `make db-check` checks that the database matches the table definitions. They run `protean db migrate`, `protean db upgrade` and `protean db check` with no `--domain`.
- A CI step that runs `protean db upgrade` and then `protean db check` after the tests. It runs only when `migrations/versions/` holds a migration, so a new project's CI passes before its first migration.

A `memory` or `elasticsearch` project gets none of the three.

The `--dry-run` list shows the empty folder as `migrations/versions/`.

## Generated Modules

### Logging Module (`shared/logging.py`)

The generated logging module provides structured logging with:

- **JSON formatting** for production environments
- **Readable formatting** for development
- **Log rotation support** with size-based rotation
- **Environment-specific log levels** (DEBUG, INFO, WARNING, ERROR)

**Key Features:**

- `get_logger(name)`: Get a configured structlog logger
- `add_context(**kwargs)`: Add context variables to all subsequent logs
- `clear_context()`: Clear all context variables
- `log_method_call`: Decorator for logging method calls
- `configure_for_testing()`: Reduce verbosity during tests

**Environment Configuration:**

The logging level is determined by `PROTEAN_ENV`, then `ENV`, then `ENVIRONMENT`:

- `production`/`staging`: INFO level
- `development`: DEBUG level
- `test`: WARNING level
- unset, or any other value: INFO level

Override with the `PROTEAN_LOG_LEVEL` environment variable.

### Exceptions Module (`shared/exceptions.py`)

Domain-specific exception hierarchy:

- `DomainException`: Base exception for all domain errors
- `InvalidStateException`: Operation attempted in invalid state
- `NotFoundException`: Requested resource not found
- `DuplicateException`: Duplicate resource creation attempt
- `ValidationException`: Domain validation failure

## Examples

### Creating a New Project

To create a new project named "authentication" in the current directory:

```
protean new authentication
```

### Specifying an Output Directory

To create a new project in a specific directory:

```
protean new authentication -o /path/to/directory
```

### Using Configuration Data

To create a project with PostgreSQL and Redis:

```
protean new authentication \
  -d author_name="John Doe" \
  -d author_email=john@example.com \
  -d database=postgresql \
  -d broker=redis
```

### Creating a Project with Example Code

To include example domain code (aggregate, commands, events, handlers):

```
protean new authentication \
  -d include_example=true \
  --defaults
```

### Quick Setup with Defaults

To quickly create a project with default options:

```
protean new my_project --defaults
```

### Building from a model

`--from-model` builds a project from a text event model and verifies it in one step. Write the model to a file:

```
aggregate Item:
    field name: string(max_length=100)
    field quantity: integer

command CreateItem:
    field name: string(max_length=100)
    field quantity: integer

event ItemCreated:
    field item_id: string
    field name: string(max_length=100)
    field quantity: integer

projection ItemSummary:
    field item_id: string(key)
    field name: string(max_length=100)

projector ItemSummaryProjector:
    for ItemSummary
    consumes ItemCreated
```

Each `field` line takes one of six types: `string`, `integer`, `float`, `boolean`, `date` and `datetime`. Two constraints go in parentheses after the type:

- **`max_length=N`:** bounds a `string` field at `N` characters.
- **`key`:** marks the projection's identity field. It is valid only on a `string` field of a projection.

A field can carry both constraints, as in `string(key, max_length=100)`.

The event carries the aggregate's id in a `string` field named after the aggregate, here `item_id`. The projection's `key` field has the same name. A `max_length` on the event's `item_id` or on the projection's key must be 36 or more, because the id is a UUID string. The `projection` and `projector` blocks are optional, and a model has both or neither.

Then point `protean new` at it:

```
protean new inventory --from-model model.txt
```

The command parses the model, creates the project (with the example slice off), and writes the slice the model describes. It then runs the same checks as [`protean verify`](https://docs.proteanhq.com/dev/reference/cli/verify/index.md) (init, check, and the project's tests) and reports the verdict. It parses the model first, so an invalid model exits with the parser's error (and its line number) before any directory is created. If the model parses but the slice cannot be generated or applied, the command prints the error, leaves the created project directory in place, and exits non-zero.

Verification imports the new project's package into the running process, so the project name cannot be one Protean itself already imports (`protean`, or a standard-library name like `json`). Such a name would import the existing module instead of the new code, so the command refuses to report a verdict and asks for a different name.

Unlike a plain `protean new`, this path does not run the post-generation setup (`uv sync`, git init, pre-commit). It composes create, generate, apply, and verify only. See [ADR-0041](https://docs.proteanhq.com/dev/adr/0041-textual-event-model-grammar-over-ir/index.md) for the design of the model grammar, and [ADR-0050](https://docs.proteanhq.com/dev/adr/0050-annotation-states-the-type-field-states-the-rules/index.md) for the removal of the `text` and `identifier` types.
