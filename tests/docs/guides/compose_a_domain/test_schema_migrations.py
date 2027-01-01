from __future__ import annotations

import configparser
import re
import shlex
import shutil
import sqlite3
import subprocess
import tomllib
from pathlib import Path

import click
import pytest
import sqlalchemy
from typer.testing import CliRunner

from protean.cli import app
from tests.docs.support import DOCS, DOCS_SRC, domain_from_config, load_example
from tests.support.migrations import (
    PRODUCT,
    PRODUCT_TABLE_WITH_PRICE,
    PRODUCT_TABLE_WITH_SKU,
    PRODUCT_WITH_PRICE,
    PRODUCT_WITH_SKU,
    PRODUCT_WITH_UNIQUE_SKU,
    MigrationsProject,
    execute,
    make_project,
    pass_copy_from,
    revision_id,
    row_count,
    table_names,
)
from tests.support.snippets import expand_includes, extract_toml_blocks

pytestmark = pytest.mark.no_test_domain

PAGE = DOCS / "guides/compose-a-domain/schema-migrations.md"
PAGE_PATH = "guides/compose-a-domain/schema-migrations.md"
TEXT = PAGE.read_text(encoding="utf-8")
TWO_PROVIDERS = "guides/compose-a-domain/schema-migrations/two_providers.toml"
NEW_FIELD_MODELS = Path(__file__).parent / "new_field_models"
DAILY_SALES = (NEW_FIELD_MODELS / "daily_sales.py").read_text(encoding="utf-8")

_BASH_FENCE = re.compile(r"^(?P<indent>[ \t]*)```bash[ \t]*$")
_INLINE_COMMAND = re.compile(r"`(protean [^`]+)`")
_OPTION = re.compile(r"^(--?[A-Za-z][\w-]*)")


def section(heading: str) -> str:
    """Return the text of the page's ``## <heading>`` section, up to the next one."""
    match = re.search(
        rf"^## {re.escape(heading)}\n(?P<body>.*?)(?=^## |\Z)",
        TEXT,
        re.MULTILINE | re.DOTALL,
    )
    assert match is not None, f"no section {heading!r} on the page"
    return match.group("body")


def bash_commands(text: str) -> list[list[str]]:
    """Return the commands in the ``bash`` blocks of ``text``, in order, as tokens."""
    commands = []
    lines = text.splitlines()
    inside = False
    for line in lines:
        if not inside:
            inside = _BASH_FENCE.match(line) is not None
            continue
        stripped = line.strip()
        if stripped.startswith("```"):
            inside = False
        elif stripped and not stripped.startswith("#"):
            commands.append(shlex.split(stripped))
    return commands


def protean_args(tokens: list[str]) -> list[str] | None:
    while tokens and re.match(r"^[A-Z_]+=", tokens[0]):
        tokens = tokens[1:]
    if not tokens or tokens[0] != "protean":
        return None
    return tokens[1:]


def sqlite_db(name: str) -> dict[str, str]:
    return {"provider": "sqlite", "database_uri": f"sqlite:///{name}"}


def only_command(heading: str, program: str) -> list[str]:
    """Return the tokens of the one ``program`` command in a section's bash blocks."""
    commands = [
        tokens
        for tokens in bash_commands(section(heading))
        if tokens and tokens[0] == program
    ]
    assert len(commands) == 1, commands
    return commands[0]


def first_revision(project: MigrationsProject) -> str:
    versions = project.versions()
    assert versions
    return revision_id(versions[0])


@pytest.mark.sqlite
def test_dev_box_commands_run_in_order(tmp_path, monkeypatch):
    commands = [
        protean_args(tokens)
        for tokens in bash_commands(section("Change a table on the dev box"))
    ]
    assert [args[:2] for args in commands if args] == [
        ["db", "init"],
        ["db", "migrate"],
        ["db", "upgrade"],
    ]
    project = make_project(tmp_path, monkeypatch, {"default": sqlite_db("shop.db")})
    project.write(PRODUCT_WITH_PRICE)

    for args in commands:
        assert args is not None
        result = project.invoke(*args)
        assert result.exit_code == 0, f"{args}: {result.output}"
        if args[1] == "migrate":
            assert len(project.versions()) == 1

    result = project.run("check")
    assert result.exit_code == 0, result.output
    assert result.stdout.strip() == "The database matches the table definitions."

    no_change = re.search(r"prints `(No changes detected[^`]*)`", TEXT)
    assert no_change is not None
    result = project.run("migrate", "-m", "nothing")
    assert result.exit_code == 0, result.output
    assert no_change.group(1) in result.output
    assert len(project.versions()) == 1


def exit_code_table() -> dict[int, str]:
    rows = re.findall(r"^\| `(\d)` \| (.+?) \|$", TEXT, re.MULTILINE)
    return {int(code): meaning for code, meaning in rows}


@pytest.mark.sqlite
def test_check_exit_codes_match_the_table(tmp_path, monkeypatch):
    assert set(exit_code_table()) == {0, 1, 2}
    project = make_project(tmp_path, monkeypatch, {"default": sqlite_db("shop.db")})
    project.write(PRODUCT)
    project.run_ok("init")
    project.run_ok("migrate", "-m", "initial")
    project.run_ok("upgrade")
    assert project.run("check").exit_code == 0

    project.write(PRODUCT_WITH_PRICE)
    differs = project.run("check")
    assert differs.exit_code == 1
    assert "price" in differs.stdout

    unusable = project.run("check", "--directory=nosuch")
    assert unusable.exit_code == 2
    assert unusable.stdout == ""
    assert "nosuch" in unusable.stderr


@pytest.mark.sqlite
def test_empty_migration_command_writes_a_file(tmp_path, monkeypatch):
    tokens = only_command("Know what autogenerate cannot do", "alembic")
    project = make_project(tmp_path, monkeypatch, {"default": sqlite_db("shop.db")})
    project.write(PRODUCT)
    project.run_ok("init")

    project.alembic(*tokens[1:])

    versions = project.versions()
    assert len(versions) == 1
    message = tokens[tokens.index("-m") + 1]
    assert message in versions[0].read_text(encoding="utf-8")


@pytest.mark.sqlite
def test_sql_range_prints_only_the_pending_migration(tmp_path, monkeypatch):
    sql_commands = [
        tokens
        for tokens in bash_commands(section("Apply migrations to production"))
        if "--sql" in tokens
    ]
    assert len(sql_commands) == 1, sql_commands
    # Offline SQL takes its dialect from the configured provider.
    assert sql_commands[0][0] == "PROTEAN_ENV=production"
    args = protean_args(sql_commands[0])
    assert args is not None
    args = args[: args.index(">")] if ">" in args else args
    assert args[:2] == ["db", "upgrade"]
    project = make_project(tmp_path, monkeypatch, {"default": sqlite_db("shop.db")})
    project.write(PRODUCT)
    project.run_ok("init")
    project.run_ok("migrate", "-m", "initial")
    project.run_ok("upgrade")
    current = first_revision(project)
    project.write(PRODUCT_WITH_PRICE)
    project.run_ok("migrate", "-m", "add price")

    ranged = project.invoke(
        *[arg.replace("<current>", current) for arg in args], "--domain", "domain.py"
    )

    assert ranged.exit_code == 0, ranged.output
    assert "ADD COLUMN price" in ranged.stdout
    assert "UPDATE alembic_version" in ranged.stdout
    assert "CREATE TABLE" not in ranged.stdout

    # Without the range, the script is for an empty database, as the page says.
    unranged = project.run("upgrade", "--sql")
    assert unranged.exit_code == 0, unranged.output
    assert "CREATE TABLE product" in unranged.stdout


LONGER_NAME = (NEW_FIELD_MODELS / "longer_name.py").read_text(encoding="utf-8")


def product_definition(url: str) -> dict[str, object]:
    """Return the columns, primary key and unique constraints of ``product``."""
    engine = sqlalchemy.create_engine(url)
    try:
        inspector = sqlalchemy.inspect(engine)
        return {
            "columns": {
                column["name"]: (str(column["type"]), column["nullable"])
                for column in inspector.get_columns("product")
            },
            "primary key": inspector.get_pk_constraint("product"),
            "unique": inspector.get_unique_constraints("product"),
        }
    finally:
        engine.dispose()


@pytest.mark.sqlite
def test_copy_from_example_prints_and_applies_the_table_copy(tmp_path, monkeypatch):
    example = load_example("guides/compose-a-domain/schema-migrations/002/migration.py")
    project = make_project(tmp_path, monkeypatch, {"default": sqlite_db("shop.db")})
    project.write(PRODUCT_WITH_PRICE)
    project.run_ok("init")
    project.run_ok("migrate", "-m", "initial")
    project.run_ok("upgrade")
    project.add_products("Lamp")
    url = f"sqlite:///{tmp_path / 'shop.db'}"
    before = product_definition(url)
    current = first_revision(project)
    source = Path(example.__file__).read_text(encoding="utf-8")
    assert source.count(example.down_revision) == 1
    (tmp_path / "migrations/versions/widen_product_name.py").write_text(
        source.replace(example.down_revision, current), encoding="utf-8"
    )
    project.write(LONGER_NAME)

    printed = project.run_ok("upgrade", f"{current}:head", "--sql").stdout

    copied = re.search(
        r"CREATE TABLE _alembic_tmp_product \((.*?)\);", printed, re.DOTALL
    )
    assert copied is not None, printed
    assert "name VARCHAR(100)" in copied.group(1)
    assert "price INTEGER" in copied.group(1)
    assert "ALTER TABLE _alembic_tmp_product RENAME TO product" in printed
    assert product_definition(url) == before

    by_hand = tmp_path / "by_hand.db"
    shutil.copyfile(tmp_path / "shop.db", by_hand)
    connection = sqlite3.connect(by_hand)
    try:
        connection.executescript(printed)
    finally:
        connection.close()

    project.run_ok("upgrade")
    project.run_ok("check")
    after = product_definition(url)
    assert after["columns"] == before["columns"] | {"name": ("VARCHAR(100)", True)}
    assert after["primary key"] == before["primary key"]
    assert after["unique"] == before["unique"]
    assert before["unique"]
    assert row_count(url, "product") == 1
    by_hand_url = f"sqlite:///{by_hand}"
    assert product_definition(by_hand_url) == after
    assert row_count(by_hand_url, "product") == 1
    assert current_revision(by_hand_url) == example.revision


def current_revision(url: str) -> str:
    engine = sqlalchemy.create_engine(url)
    try:
        with engine.connect() as connection:
            return connection.execute(
                sqlalchemy.text("SELECT version_num FROM alembic_version")
            ).scalar_one()
    finally:
        engine.dispose()


def run_page_script(folder: Path, script: str) -> subprocess.CompletedProcess[str]:
    """Run ``script`` as ``upgrade.sql`` with the page's ``sqlite3`` command."""
    tokens = only_command("Apply migrations to production", "sqlite3")
    (folder / "upgrade.sql").write_text(script, encoding="utf-8")
    return subprocess.run(
        tokens, check=False, cwd=folder, capture_output=True, text=True, timeout=60
    )


needs_sqlite_shell = pytest.mark.skipif(
    shutil.which("sqlite3") is None, reason="needs the sqlite3 shell"
)


@pytest.mark.sqlite
@needs_sqlite_shell
@pytest.mark.parametrize(
    ("second_sku", "applied"), [("B-2", True), ("A-1", False)], ids=["unique", "shared"]
)
def test_sqlite_command_applies_the_whole_script_or_none_of_it(
    tmp_path, monkeypatch, second_sku, applied
):
    project = make_project(tmp_path, monkeypatch, {"default": sqlite_db("shop.db")})
    project.write(PRODUCT_WITH_SKU)
    project.run_ok("init")
    project.run_ok("migrate", "-m", "initial")
    project.run_ok("upgrade")
    project.add_products("Lamp", "Desk")
    url = f"sqlite:///{tmp_path / 'shop.db'}"
    execute(
        url,
        "UPDATE product SET sku = 'A-1' WHERE name = 'Lamp'",
        f"UPDATE product SET sku = '{second_sku}' WHERE name = 'Desk'",
    )
    before = product_definition(url)
    initial = project.versions()[0]
    project.write(PRODUCT_WITH_UNIQUE_SKU)
    project.run_ok("migrate", "-m", "unique sku")
    (latest,) = set(project.versions()) - {initial}
    pass_copy_from(latest, PRODUCT_TABLE_WITH_SKU)
    current = revision_id(initial)
    printed = project.run_ok("upgrade", f"{current}:head", "--sql").stdout

    result = run_page_script(tmp_path, printed)

    assert row_count(url, "product") == 2
    assert "_alembic_tmp_product" not in table_names(url)
    if applied:
        assert result.returncode == 0, result.stderr
        assert current_revision(url) == revision_id(latest)
        project.run_ok("check")
    else:
        assert result.returncode != 0
        assert "UNIQUE constraint failed" in result.stderr
        assert current_revision(url) == current
        assert product_definition(url) == before


@pytest.mark.sqlite
@needs_sqlite_shell
def test_sqlite_shell_cannot_copy_a_table_with_a_decimal_field(tmp_path, monkeypatch):
    model = PRODUCT_WITH_PRICE.replace("price: int", "price: Decimal")
    assert model != PRODUCT_WITH_PRICE
    model = f"from decimal import Decimal\n\n{model}"
    integer = "sa.Column('price', sa.Integer())"
    assert integer in PRODUCT_TABLE_WITH_PRICE
    table = PRODUCT_TABLE_WITH_PRICE.replace(
        integer, "sa.Column('price', sa.String(collation='protean_decimal'))"
    )
    project = make_project(tmp_path, monkeypatch, {"default": sqlite_db("shop.db")})
    project.write(model)
    project.run_ok("init")
    project.run_ok("migrate", "-m", "initial")
    project.run_ok("upgrade")
    project.add_products("Lamp")
    url = f"sqlite:///{tmp_path / 'shop.db'}"
    initial = project.versions()[0]
    project.write(model.replace("max_length=50", "max_length=100"))
    project.run_ok("migrate", "-m", "longer name")
    (latest,) = set(project.versions()) - {initial}
    generated = latest.read_text(encoding="utf-8")
    pass_copy_from(latest, table)
    current = revision_id(initial)
    printed = project.run_ok("upgrade", f"{current}:head", "--sql").stdout

    result = run_page_script(tmp_path, printed)

    assert result.returncode != 0
    assert "no such collation sequence: protean_decimal" in result.stderr
    assert row_count(url, "product") == 1
    assert current_revision(url) == current

    # The deploy job's command needs no ``copy_from`` and applies the migration.
    latest.write_text(generated, encoding="utf-8")
    project.run_ok("upgrade")
    project.run_ok("check")
    assert row_count(url, "product") == 1


@pytest.mark.sqlite
def test_sql_without_copy_from_ends_with_the_quoted_error(tmp_path, monkeypatch):
    quoted = re.search(
        r"exits 1 with an error that starts `([^`]+)`", " ".join(TEXT.split())
    )
    assert quoted is not None
    project = make_project(tmp_path, monkeypatch, {"default": sqlite_db("shop.db")})
    project.write(PRODUCT_WITH_PRICE)
    project.run_ok("init")
    project.run_ok("migrate", "-m", "initial")
    project.run_ok("upgrade")
    url = f"sqlite:///{tmp_path / 'shop.db'}"
    before = product_definition(url)
    project.write(LONGER_NAME)
    project.run_ok("migrate", "-m", "longer name")

    # Without a range, the SQL of the first migration comes before the error.
    result = project.run("upgrade", "--sql")

    assert result.exit_code == 1
    printed, error, message = result.stdout.partition(f"Error: {quoted.group(1)}")
    assert error, result.stdout
    assert "CREATE TABLE product" in printed
    assert "copy_from" in message
    assert len(message.strip().splitlines()) == 1
    assert product_definition(url) == before


@pytest.mark.sqlite
def test_stamp_head_adopts_an_existing_database(tmp_path, monkeypatch):
    tokens = only_command("Adopt migrations on an existing database", "alembic")
    project = make_project(tmp_path, monkeypatch, {"default": sqlite_db("prod.db")})
    project.write(PRODUCT_WITH_PRICE)
    project.run_ok("setup")
    project.add_products("Lamp")

    project.databases = {"default": sqlite_db("dev.db")}
    project.write(PRODUCT_WITH_PRICE)
    project.run_ok("init")
    project.run_ok("migrate", "-m", "initial schema")

    project.databases = {"default": sqlite_db("prod.db")}
    project.write(PRODUCT_WITH_PRICE)
    project.alembic(*tokens[1:])

    project.run_ok("check")
    result = project.run_ok("upgrade")
    assert "already exists" not in result.output
    assert row_count(f"sqlite:///{tmp_path / 'prod.db'}", "product") == 1


@pytest.mark.sqlite
def test_setup_then_upgrade_on_one_database_fails(tmp_path, monkeypatch):
    assert "Do not mix `protean db setup` and migrations" in TEXT
    project = make_project(tmp_path, monkeypatch, {"default": sqlite_db("shop.db")})
    project.write(PRODUCT)
    project.run_ok("init")
    project.run_ok("migrate", "-m", "initial")
    project.run_ok("setup")

    result = project.run("upgrade")

    assert result.exit_code != 0
    assert "already exists" in result.output


@pytest.mark.sqlite
def test_setup_after_upgrade_leaves_the_migrated_tables(tmp_path, monkeypatch):
    """The production checklist runs ``setup`` for Elasticsearch after ``upgrade``."""
    project = make_project(tmp_path, monkeypatch, {"default": sqlite_db("shop.db")})
    project.write(PRODUCT)
    project.run_ok("init")
    project.run_ok("migrate", "-m", "initial")
    project.run_ok("upgrade")

    project.run_ok("setup")

    project.run_ok("check")
    project.run_ok("upgrade")


@pytest.mark.sqlite
def test_second_provider_commands_run_in_order(tmp_path, monkeypatch):
    commands = [
        protean_args(tokens)
        for tokens in bash_commands(section("Give each provider its own folder"))
    ]
    assert [args[:2] for args in commands if args] == [
        ["db", "init"],
        ["db", "migrate"],
        ["db", "upgrade"],
    ]
    project = make_project(
        tmp_path,
        monkeypatch,
        {"default": sqlite_db("shop.db"), "reporting": sqlite_db("reporting.db")},
    )
    project.write(DAILY_SALES)

    for args in commands:
        assert args is not None
        result = project.invoke(*args)
        assert result.exit_code == 0, f"{args}: {result.output}"

    versions = sorted((tmp_path / "migrations/reporting/versions").glob("*.py"))
    assert len(versions) == 1
    result = project.run("check", "--directory=migrations/reporting")
    assert result.exit_code == 0, result.output

    written = configparser.RawConfigParser()
    written.read(tmp_path / "migrations/reporting/alembic.ini", encoding="utf-8")
    shown = ini_keys(section("Give each provider its own folder"))
    assert set(shown) == {"protean_domain", "protean_provider", "protean_root"}
    for key, value in shown.items():
        assert written.get("alembic", key) == value


@pytest.mark.sqlite
def test_two_providers_on_one_database_overwrite_the_revision(tmp_path, monkeypatch):
    assert "two\nproviders on one schema overwrite each other's revision" in TEXT
    project = make_project(
        tmp_path,
        monkeypatch,
        {"default": sqlite_db("shop.db"), "reporting": sqlite_db("shop.db")},
    )
    project.write(PRODUCT + DAILY_SALES)
    project.run_ok("init")
    project.run_ok("migrate", "-m", "create product")
    project.run_ok("upgrade")
    reporting = "--directory=migrations/reporting"
    project.run_ok("init", "--provider=reporting", reporting)

    result = project.run("migrate", "-m", "create report tables", reporting)

    assert result.exit_code != 0
    assert "Can't locate revision" in result.output, result.output


def ini_keys(text: str) -> dict[str, str]:
    """Return the ``key = value`` pairs of the single ``ini`` block in ``text``."""
    blocks = re.findall(r"^```ini\n(.*?)^```", text, re.MULTILINE | re.DOTALL)
    assert len(blocks) == 1
    pairs = [
        line.split("=", 1)
        for line in blocks[0].splitlines()
        if line.strip() and not line.startswith("#")
    ]
    return {key.strip(): value.strip() for key, value in pairs}


def toml_blocks() -> list[str]:
    expanded = expand_includes(TEXT, [DOCS_SRC])
    return [
        block.source for block in extract_toml_blocks(expanded) if not block.fragment
    ]


def test_page_has_a_toml_block_with_databases():
    configs = [tomllib.loads(source) for source in toml_blocks()]

    assert any("databases" in config for config in configs)


@pytest.mark.sqlite
@pytest.mark.parametrize("source", toml_blocks())
def test_toml_block_initializes_a_domain(source, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("REPORTING_DATABASE_URL", raising=False)
    domain = domain_from_config(TWO_PROVIDERS, tmp_path, text=source)

    configured = tomllib.loads(source)["databases"]
    assert configured

    domain.init(traverse=False)
    try:
        for name, settings in configured.items():
            assert domain.databases[name].config["provider"] == settings["provider"]
    finally:
        domain.close()


def page_commands() -> list[list[str]]:
    """Return every ``protean`` command in the page's code blocks and inline code."""
    token_lists = bash_commands(TEXT) + [
        shlex.split(match) for match in _INLINE_COMMAND.findall(TEXT)
    ]
    return [args for args in map(protean_args, token_lists) if args]


def command_options() -> list[tuple[str, str]]:
    """Return the (command, option) pairs the page names, with ``""`` for each command."""
    pairs = set()
    for args in page_commands():
        command = args[:2] if args[0] == "db" else args[:1]
        pairs.add((" ".join(command), ""))
        for token in args[len(command) :]:
            match = _OPTION.match(token)
            if match:
                pairs.add((" ".join(command), match.group(1)))
    return sorted(pairs)


COMMAND_OPTIONS = command_options()


def test_page_names_every_migration_command():
    commands = {command for command, _ in COMMAND_OPTIONS}

    assert {
        "db init",
        "db migrate",
        "db upgrade",
        "db downgrade",
        "db check",
        "upgrade",
    } <= commands
    assert ("upgrade", "--check") in COMMAND_OPTIONS
    assert ("db upgrade", "--sql") in COMMAND_OPTIONS
    assert ("db init", "--provider") in COMMAND_OPTIONS


@pytest.mark.parametrize(
    ("command", "option"),
    COMMAND_OPTIONS,
    ids=[f"{command} {option}".strip() for command, option in COMMAND_OPTIONS],
)
def test_command_help_lists_the_option(command, option):
    result = CliRunner().invoke(app, [*command.split(), "--help"])

    assert result.exit_code == 0, result.output
    # Rich colors the help when CI forces color, and the color codes split an
    # option name such as ``--directory``.
    output = click.unstyle(result.output)
    # A whole-word match, so ``--dir`` does not pass on ``--directory``.
    assert re.search(rf"(?<![\w-]){re.escape(option)}(?![\w-])", output)


@pytest.mark.sqlite
def test_metadata_example_lists_the_product_table():
    example = load_example("guides/compose-a-domain/schema-migrations/001/domain.py")

    assert example.tables == {"product": ["_version", "id", "name", "price"]}


def test_page_follows_production_configuration_in_the_nav():
    nav = [
        line.strip()
        for line in (DOCS.parent / "mkdocs.yml")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip().startswith("- guides/compose-a-domain/")
    ]
    position = nav.index(f"- {PAGE_PATH}")

    assert nav[position - 1] == "- guides/compose-a-domain/production-configuration.md"


def test_autogenerate_limits_come_before_production():
    limits = TEXT.index("\n## Know what autogenerate cannot do\n")
    production = TEXT.index("\n## Apply migrations to production\n")

    assert limits < production


@pytest.mark.parametrize(
    "page",
    [
        "guides/compose-a-domain/production-configuration.md",
        "reference/cli/data/database.md",
        "guides/domain-definition/indexes.md",
        "patterns/index-aggregates-for-query-paths.md",
        "guides/server/outbox.md",
        "guides/consume-state/projectors.md",
        "guides/consume-state/subscribers.md",
    ],
)
def test_page_links_to_the_guide(page):
    text = (DOCS / page).read_text(encoding="utf-8")

    assert re.search(r"\]\(([^)\s]*/)?schema-migrations\.md[)#]", text)


PRODUCT_WITH_REQUIRED_PRICE = (NEW_FIELD_MODELS / "required_price.py").read_text(
    encoding="utf-8"
)
PRODUCT_WITH_DEFAULT_PRICE = (NEW_FIELD_MODELS / "default_price.py").read_text(
    encoding="utf-8"
)
PRODUCT_WITH_REQUIRED_DEFAULT_PRICE = (
    NEW_FIELD_MODELS / "required_default_price.py"
).read_text(encoding="utf-8")


def migrate_new_field_over_a_row(project, model: str):
    """Bring ``Product`` with one row to head, then migrate to ``model``."""
    project.write(PRODUCT)
    project.run_ok("init")
    project.run_ok("migrate", "-m", "initial")
    project.run_ok("upgrade")
    project.add_products("Lamp")
    project.write(model)
    project.run_ok("migrate", "-m", "add price")


@pytest.mark.sqlite
def test_a_required_new_field_fails_the_upgrade_over_existing_rows(
    tmp_path, monkeypatch
):
    assert "It adds a `NOT NULL` column with no database default." in TEXT
    project = make_project(tmp_path, monkeypatch, {"default": sqlite_db("shop.db")})
    migrate_new_field_over_a_row(project, PRODUCT_WITH_REQUIRED_PRICE)

    result = project.run("upgrade")

    assert result.exit_code != 0
    assert "NOT NULL" in str(result.exception) + result.output


@pytest.mark.sqlite
@pytest.mark.parametrize(
    "model",
    [
        PRODUCT_WITH_PRICE,
        PRODUCT_WITH_DEFAULT_PRICE,
        PRODUCT_WITH_REQUIRED_DEFAULT_PRICE,
    ],
)
def test_an_optional_or_defaulted_new_field_keeps_old_release_inserts_working(
    tmp_path, monkeypatch, model
):
    assert "so the field maps to a nullable column." in " ".join(TEXT.split())
    project = make_project(tmp_path, monkeypatch, {"default": sqlite_db("shop.db")})
    migrate_new_field_over_a_row(project, model)
    project.run_ok("upgrade")

    project.write(PRODUCT)
    project.add_products("Desk")

    assert row_count(f"sqlite:///{tmp_path / 'shop.db'}", "product") == 2
