"""The ``protean`` commands of Fidelis chapters 12 to 22 run as the pages show them.

Each command test writes a project the way a reader has it after chapter 8: the
chapter's Full Source as ``fidelis.py`` and a ``domain.toml`` that uses Message
DB and Redis. It runs ``python fidelis.py`` in a child process, as the reader
does, and then each command with ``CliRunner`` from the project folder.

The CLI initializes the domain again on each call, which empties an in-memory
store, so the tests need the Message DB event store and the Redis broker.
Other tests check the TOML blocks of the pages and load the chapter 22 Full
Source with the production configuration.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest
import redis
from typer.testing import CliRunner

from protean.cli import app
from tests.docs.support import DOCS, DOCS_SRC, EXAMPLE_TESTS_TIMEOUT, load_example
from tests.shared import MESSAGE_DB_URI, POSTGRES_URI, REDIS_URI

pytestmark = pytest.mark.no_test_domain


def _needs_services(cls):
    """Mark a test that needs Message DB and Redis."""
    return pytest.mark.message_db(pytest.mark.redis(cls))


CHAPTERS = DOCS_SRC / "guides" / "getting-started" / "es-tutorial"
PAGES = DOCS / "tutorials" / "fidelis"

# The chapter 8 configuration, with the retry delay at zero so that
# ``protean server --test-mode`` moves a failing message to the DLQ before it
# stops. Chapter 19 adds the priority lanes. The chapter 19 and 20 tests add
# chapter 8's SQLite database, which their ``protean db setup`` calls need.
PROJECT_TOML = f"""\
event_processing = "async"
command_processing = "async"
{{database}}
[brokers.default]
provider = "redis"
URI = "{REDIS_URI}"

[event_store]
provider = "message_db"
database_uri = "{MESSAGE_DB_URI}"

[server]
default_subscription_type = "stream"
messages_per_tick = 100

[server.stream_subscription]
blocking_timeout_ms = 100
max_retries = 3
retry_delay_seconds = 0
enable_dlq = true

[server.priority_lanes]
enabled = true
threshold = 0
backfill_suffix = "backfill"
"""

SQLITE_DATABASE = """
[databases.default]
provider = "sqlite"
database_uri = "sqlite:///fidelis.db"
"""

runner = CliRunner()


class FidelisProject:
    """A reader's Fidelis project folder holding one chapter's Full Source."""

    def __init__(self, folder: Path, chapter: str) -> None:
        self.folder = folder
        self.chapter = chapter

    def write(self, *, database: bool = False) -> None:
        shutil.copy(CHAPTERS / self.chapter / "domain.py", self.folder / "fidelis.py")
        toml = PROJECT_TOML.format(database=SQLITE_DATABASE if database else "")
        (self.folder / "domain.toml").write_text(toml, encoding="utf-8")

    def run_script(self) -> str:
        """Run ``python fidelis.py`` and return what it prints."""
        result = subprocess.run(
            [sys.executable, "fidelis.py"],
            cwd=self.folder,
            capture_output=True,
            text=True,
            timeout=EXAMPLE_TESTS_TIMEOUT,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        return result.stdout

    def protean(self, *args: str, input: str | None = None) -> str:
        """Run ``protean <args> --domain=fidelis`` and return its output.

        Each command imports ``fidelis.py`` afresh, as it does in the reader's shell.
        """
        try:
            result = runner.invoke(app, [*args, "--domain=fidelis"], input=input)
        finally:
            self.unload()
        assert result.exit_code == 0, result.output
        return result.stdout

    def unload(self) -> None:
        """Close the domain the CLI imported."""
        module = sys.modules.pop("fidelis", None)
        if module is not None:
            module.domain.close()


def _redis() -> redis.Redis:
    return redis.Redis.from_url(REDIS_URI)


@pytest.fixture
def project(tmp_path, monkeypatch) -> Iterator[FidelisProject]:
    monkeypatch.chdir(tmp_path)
    # The CLI puts the project folder on ``sys.path`` to import ``fidelis``.
    # ``syspath_prepend`` restores ``sys.path`` after the test.
    monkeypatch.syspath_prepend(str(tmp_path))
    client = _redis()
    client.flushdb()
    fidelis = FidelisProject(tmp_path, "")
    yield fidelis
    fidelis.unload()
    client.flushdb()
    client.close()


def _account_id(output: str) -> str:
    """Return the account ID from the ``Account opened: <id>`` line of a run."""
    for line in output.splitlines():
        if "opened: " in line:
            return line.rsplit("opened: ", 1)[1].strip()
    raise AssertionError(f"no account ID in:\n{output}")


@_needs_services
class TestSnapshots:
    def test_snapshot_commands(self, project):
        project.chapter = "ch12"
        project.write()
        account_id = _account_id(project.run_script())

        output = project.protean(
            "snapshot",
            "create",
            "--aggregate=Account",
            f"--identifier={account_id}",
        )
        assert f"Snapshot created for Account with identifier {account_id}." in output

        output = project.protean("snapshot", "create", "--aggregate=Account")
        assert "Created 1 snapshot(s) for Account." in output

        output = project.protean("snapshot", "create")
        assert "Account: 1 snapshot(s)" in output
        assert "Created 1 snapshot(s) across 1 aggregate(s)." in output


@_needs_services
class TestTemporalQueries:
    def test_history_commands(self, project):
        project.chapter = "ch13"
        project.write()
        account_id = _account_id(project.run_script())

        output = project.protean(
            "events", "history", "--aggregate=Account", f"--id={account_id}"
        )
        assert "Fidelis.WithdrawalMade.v1" in output
        assert "5 event(s), current version: 4" in output

        output = project.protean(
            "events", "history", "--aggregate=Account", f"--id={account_id}", "--data"
        )
        assert '"reference": "paycheck"' in output


@_needs_services
class TestMessageTracing:
    def test_trace_commands(self, project):
        project.chapter = "ch16"
        project.write()
        account_id = _account_id(project.run_script())

        output = project.protean("events", "trace", "audit-trail-dep-9921")
        assert "CMD Fidelis.MakeDeposit.v1" in output
        assert "EVT Fidelis.DepositMade.v1" in output
        assert (
            "Causation tree: 2 message(s) for correlation ID 'audit-trail-dep-9921'"
            in output
        )

        output = project.protean("events", "trace", "audit-trail-dep-9921", "--flat")
        assert "Found 2 event(s) for correlation ID 'audit-trail-dep-9921'" in output

        output = project.protean(
            "events", "read", f"fidelis::account-{account_id}", "--trace"
        )
        assert "Correlation ID" in output
        assert "Showing 2 event(s) from position 0" in output

        output = project.protean("events", "search", "--type=DepositMade", "--trace")
        assert "Found 1 event(s) matching type 'DepositMade'" in output


@_needs_services
class TestDeadLetterQueues:
    def _fill_the_dlq(self, project) -> None:
        project.chapter = "ch17"
        project.write()
        project.run_script()
        project.protean("server", "--test-mode")

    def _dlq_ids(self) -> list[str]:
        client = _redis()
        try:
            entries = client.xrange("fidelis::account:dlq")
        finally:
            client.close()
        return [entry_id.decode() for entry_id, _ in entries]

    def test_fix_and_replay_cycle(self, project):
        self._fill_the_dlq(project)

        output = project.protean("dlq", "list")
        for column in (
            "DLQ ID",
            "Subscription",
            "Consumer Group",
            "Failure Reason",
            "Failed At",
            "Retries",
        ):
            assert column in output
        assert "unknown" in output
        assert "2 DLQ message(s) found." in output

        output = project.protean("dlq", "list", "--subscription=fidelis::account")
        assert "2 DLQ message(s) found." in output

        dlq_ids = self._dlq_ids()
        assert len(dlq_ids) == 2
        output = project.protean("dlq", "inspect", dlq_ids[0])
        assert "Failure Reason:  unknown" in output
        assert "Retry Count:     3" in output
        assert '"reference": null' in output

        # The reader fixes the handler and restarts the server.
        source = project.folder / "fidelis.py"
        buggy = 'if event.reference.startswith("WIRE-")'
        fixed = 'if (event.reference or "").startswith("WIRE-")'
        text = source.read_text(encoding="utf-8")
        assert buggy in text
        source.write_text(text.replace(buggy, fixed), encoding="utf-8")

        output = project.protean("dlq", "replay", dlq_ids[0])
        assert (
            f"Replayed message '{dlq_ids[0]}' to stream 'fidelis::account'." in output
        )

        output = project.protean(
            "dlq", "replay-all", "--subscription=fidelis::account", input="y\n"
        )
        assert "Replayed 1 message(s) to stream 'fidelis::account'." in output

        project.protean("server", "--test-mode")
        output = project.protean("dlq", "list")
        assert "No DLQ messages found." in output

    def test_purge(self, project):
        self._fill_the_dlq(project)

        output = project.protean(
            "dlq", "purge", "--subscription=fidelis::account", input="y\n"
        )
        assert "Purged 2 message(s) from DLQ." in output

        output = project.protean("dlq", "list")
        assert "No DLQ messages found." in output


@_needs_services
class TestMonitoringHealth:
    def test_subscription_status(self, project):
        project.chapter = "ch18"
        project.write()
        project.run_script()

        output = project.protean("subscriptions", "status")
        for column in (
            "Handler",
            "Type",
            "Stream",
            "Lag",
            "Lag (s)",
            "Pending",
            "DLQ",
            "Consumers",
            "Status",
        ):
            assert column in output
        assert "4 subscription(s), 1 ok, 3 unknown" in output

        project.protean("server", "--test-mode")
        output = project.protean("subscriptions", "status")
        assert "4 subscription(s), 4 ok" in output

        output = project.protean("subscriptions", "status", "--json")
        statuses = json.loads(output)["data"]["subscriptions"]
        assert {status["handler_name"] for status in statuses} == {
            "AccountCommandHandler",
            "AccountSummaryProjector",
            "ComplianceAlertHandler",
            "OutboxProcessor",
        }

    def test_observatory_starts_on_the_port(self, project, monkeypatch):
        from protean.server.observatory import Observatory

        calls = []
        monkeypatch.setattr(
            Observatory, "run", lambda self, host, port: calls.append((host, port))
        )
        project.chapter = "ch18"
        project.write()

        project.protean("observatory", "--port=9000")
        assert calls == [("127.0.0.1", 9000)]


@_needs_services
@pytest.mark.sqlite
class TestPriorityLanes:
    def test_bulk_events_go_to_the_backfill_stream(self, project):
        project.chapter = "ch19"
        project.write(database=True)
        output = project.protean("db", "setup")
        assert "Database tables created successfully." in output

        output = project.run_script()
        assert "All checks passed!" in output
        project.protean("server", "--test-mode")

        client = _redis()
        try:
            # The account opening and the paycheck deposit, then the three
            # migration deposits.
            assert client.xlen("fidelis::account") == 2
            assert client.xlen("fidelis::account:backfill") == 3
            groups = client.xinfo_groups("fidelis::account:backfill")
        finally:
            client.close()
        assert [group["name"].decode() for group in groups] == [
            "fidelis.NotificationHandler"
        ]
        assert groups[0]["lag"] == 0

        output = project.protean("subscriptions", "status")
        assert "NotificationHandler" in output


@_needs_services
@pytest.mark.sqlite
class TestRebuildingProjections:
    def test_rebuild_commands(self, project):
        project.chapter = "ch20"
        project.write(database=True)
        project.protean("db", "setup")
        output = project.run_script()
        assert "Rebuilt 'AccountSummary': 3 events processed, 0 skipped" in output

        output = project.protean("projection", "rebuild", "--projection=AccountSummary")
        assert (
            "Rebuilt projection 'AccountSummary': 3 events processed through "
            "1 projector(s) across 1 category/categories." in output
        )

        output = project.protean(
            "projection", "rebuild", "--projection=AccountSummary", "--batch-size=1000"
        )
        assert "3 events processed" in output

        output = project.protean("projection", "rebuild")
        assert "AccountSummary: 3 events processed" in output
        assert "Rebuilt 1 projection(s), 3 total events processed." in output


@_needs_services
class TestEventStoreAsADatabase:
    def test_event_store_commands(self, project):
        project.chapter = "ch21"
        project.write()
        output = project.run_script()
        account_id = _account_id(output.splitlines()[0])
        stream = f"fidelis::account-{account_id}"

        output = project.protean("events", "read", stream)
        assert "Showing 3 event(s) from position 0" in output

        output = project.protean("events", "read", stream, "--data")
        assert '"reference": "rent"' in output

        output = project.protean("events", "read", stream, "--from=1", "--limit=2")
        assert "Showing 2 event(s) from position 1" in output

        output = project.protean("events", "read", "fidelis::account", "--limit=10")
        assert "Showing 6 event(s) from position 0" in output

        output = project.protean("events", "stats")
        assert "Total: 6 event(s) across 2 aggregate instance(s)" in output

        output = project.protean("events", "search", "--type=DepositMade")
        assert "Found 2 event(s) matching type 'DepositMade'" in output

        output = project.protean("events", "search", "--type=deposit")
        assert "Found 4 event(s) matching type 'deposit'" in output


def _fenced_blocks(page: Path) -> list[tuple[str, str]]:
    """Return each fenced block of ``page`` as ``(language, body)``, in page order."""
    blocks, language, block = [], None, []
    for line in page.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if language is None and stripped.startswith("```") and stripped != "```":
            language, block = stripped[3:], []
        elif language is not None and stripped == "```":
            blocks.append((language, "\n".join(block)))
            language = None
        elif language is not None:
            block.append(line)
    return blocks


def _toml_blocks(page: Path) -> list[str]:
    return [body for language, body in _fenced_blocks(page) if language == "toml"]


def _pages() -> list[Path]:
    pages = sorted(
        page
        for page in PAGES.glob("*.md")
        if page.name[:2].isdigit() and 12 <= int(page.name[:2]) <= 22
    )
    assert len(pages) == 11
    return pages


TOP_LEVEL_KEYS = {"snapshot_threshold", "event_processing", "command_processing"}


def _tables(config: dict) -> Iterator[dict]:
    for value in config.values():
        if isinstance(value, dict):
            yield value
            yield from _tables(value)


@pytest.mark.parametrize("page", _pages(), ids=lambda page: page.stem)
def test_toml_blocks_parse_and_keep_top_level_keys_at_the_top(page):
    for block in _toml_blocks(page):
        for table in _tables(tomllib.loads(block)):
            assert not TOP_LEVEL_KEYS & table.keys()


def _production_toml() -> str:
    """Return the production ``domain.toml`` block of chapter 22."""
    blocks = [
        block
        for block in _toml_blocks(PAGES / "22-the-full-picture.md")
        if "[event_store]" in block
    ]
    assert len(blocks) == 1
    return blocks[0]


def test_production_configuration_sets_each_key_where_protean_reads_it():
    config = tomllib.loads(_production_toml())

    assert config["snapshot_threshold"] == 100
    assert config["event_processing"] == "async"
    assert config["command_processing"] == "async"
    assert "enable_outbox" not in config
    assert config["brokers"]["default"]["URI"] == "${REDIS_URL}"
    assert "url" not in config["brokers"]["default"]


def test_snapshots_chapter_restores_domain_toml_before_setting_the_threshold():
    blocks = _fenced_blocks(PAGES / "12-snapshots.md")
    restore = [
        index
        for index, (language, body) in enumerate(blocks)
        if language == "shell"
        and "mv domain.toml.ch08 domain.toml" in body
        and "docker start fidelis-redis fidelis-message-db" in body
    ]
    threshold = [
        index
        for index, (language, body) in enumerate(blocks)
        if language == "toml" and "snapshot_threshold" in body
    ]
    assert len(restore) == 1
    assert len(threshold) == 1
    assert restore[0] < threshold[0]


def test_snapshots_chapter_says_the_counts_cover_every_account():
    text = (PAGES / "12-snapshots.md").read_text(encoding="utf-8")
    command = text.index(
        "$ protean snapshot create --aggregate=Account --domain=fidelis"
    )
    paragraph = text[: text.rindex("```shell", 0, command)].rsplit("\n\n", 2)[-2]
    assert "each account in the event store" in paragraph


def _message_db_run_commands(page: Path) -> list[str]:
    """Return each ``docker run`` line of ``page`` that starts Message DB."""
    return [
        line
        for language, body in _fenced_blocks(page)
        if language == "shell"
        for line in body.splitlines()
        if line.startswith("docker run ") and "fidelis-message-db" in line
    ]


EMPTY_STORE_PAGES = ["20-rebuilding-projections.md", "21-event-store-database.md"]


@pytest.mark.parametrize("name", EMPTY_STORE_PAGES)
def test_chapter_empties_the_event_store_before_running_its_script(name):
    blocks = _fenced_blocks(PAGES / name)
    resets = [
        (index, body)
        for index, (language, body) in enumerate(blocks)
        if language == "shell" and "docker rm -f fidelis-message-db" in body
    ]
    scripts = [
        index for index, (_, body) in enumerate(blocks) if "python fidelis.py" in body
    ]
    assert len(resets) == 1
    assert scripts

    index, body = resets[0]
    remove, run = body.splitlines()
    assert remove == "docker rm -f fidelis-message-db"
    assert run.startswith("docker run ")
    assert "--name fidelis-message-db " in run
    assert index < scripts[0]


@pytest.mark.parametrize("name", EMPTY_STORE_PAGES)
def test_chapter_recreates_message_db_with_the_chapter_8_command(name):
    chapter_8 = _message_db_run_commands(PAGES / "08-going-async.md")
    assert len(chapter_8) == 1

    assert _message_db_run_commands(PAGES / name) == chapter_8


@pytest.mark.parametrize("name", EMPTY_STORE_PAGES)
def test_chapter_says_why_it_empties_the_event_store(name):
    text = (PAGES / name).read_text(encoding="utf-8")
    heading = "## Starting with an Empty Event Store\n"
    assert text.count(heading) == 1

    reason = text.split(heading)[1].split("```shell", 1)[0]
    assert (
        "This chapter's output counts only the events its own script writes"
        in " ".join(reason.split())
    )


@pytest.mark.parametrize(
    ("name", "command", "count"),
    [
        (
            "20-rebuilding-projections.md",
            "python fidelis.py",
            "Rebuilt 'AccountSummary': 3 events processed, 0 skipped",
        ),
        (
            "20-rebuilding-projections.md",
            "protean projection rebuild --domain=fidelis",
            "Rebuilt 1 projection(s), 3 total events processed.",
        ),
        (
            "21-event-store-database.md",
            'protean events read "fidelis::account" --limit=10 --domain=fidelis',
            "Showing 6 event(s) from position 0",
        ),
        (
            "21-event-store-database.md",
            "protean events stats --domain=fidelis",
            "Total: 6 event(s) across 2 aggregate instance(s)",
        ),
    ],
)
def test_chapter_shows_the_counts_of_an_empty_event_store(name, command, count):
    outputs = [
        body.splitlines()[1:]
        for _, body in _fenced_blocks(PAGES / name)
        if body.startswith(f"$ {command}\n")
    ]
    assert len(outputs) == 1
    assert count in outputs[0]


def test_priority_lanes_toml_blocks_extend_the_chapter_8_domain_toml():
    chapter_8 = (CHAPTERS / "ch08" / "project" / "domain.toml").read_text(
        encoding="utf-8"
    )
    blocks = _toml_blocks(PAGES / "19-priority-lanes.md")
    assert blocks

    config = tomllib.loads("\n\n".join([chapter_8, *blocks]))

    assert config["server"]["priority_lanes"]["enabled"] is True


@pytest.mark.message_db
@pytest.mark.redis
@pytest.mark.postgresql
def test_full_source_keeps_the_production_configuration(tmp_path, monkeypatch):
    shutil.copy(CHAPTERS / "ch22" / "domain.py", tmp_path / "fidelis.py")
    (tmp_path / "domain.toml").write_text(_production_toml(), encoding="utf-8")
    monkeypatch.setenv("DATABASE_URL", POSTGRES_URI)
    monkeypatch.setenv("REDIS_URL", REDIS_URI)
    monkeypatch.setenv("MESSAGE_DB_URL", MESSAGE_DB_URI)

    fidelis = load_example("fidelis.py", root=tmp_path)

    config = fidelis.domain.config
    assert config["event_processing"] == "async"
    assert config["command_processing"] == "async"
    assert config["snapshot_threshold"] == 100
    assert config["databases"]["default"]["provider"] == "postgresql"
    assert config["brokers"]["default"]["provider"] == "redis"
    assert config["event_store"]["provider"] == "message_db"


@_needs_services
def test_full_source_runs_its_demo_with_the_chapter_8_configuration(project):
    project.chapter = "ch22"
    project.write()

    assert project.run_script().splitlines()[-1] == "All checks passed!"
