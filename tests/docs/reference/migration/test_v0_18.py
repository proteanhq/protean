"""Tests on the upgrade page, including its inline "before" code.

The "before" code uses the old API and has no ``docs_src`` file. This module
builds each part of it that the page says raises or warns.
"""

import pathlib
import re

import pytest

from protean import Aggregate, DatabaseModel, Domain, Event, Index, apply
from protean._deprecation import DEPRECATIONS, RemovedInProtean020Warning
from protean.exceptions import ConfigurationError, IncorrectUsageError, ValidationError
from protean.fields import FieldSpec, auto, field
from protean.server.supervisor import Supervisor

pytestmark = pytest.mark.no_test_domain


class TestSupervisorLogLevel:
    def test_debug_true_still_works_and_warns(self):
        with pytest.warns(RemovedInProtean020Warning):
            supervisor = Supervisor("my_package.domain", num_workers=4, debug=True)

        assert supervisor.log_level == "DEBUG"

    def test_log_level_wins_over_debug(self):
        with pytest.warns(RemovedInProtean020Warning):
            supervisor = Supervisor(
                "my_package.domain", num_workers=1, debug=True, log_level="INFO"
            )

        assert supervisor.log_level == "INFO"


class TestSanitizeDefault:
    def build(self):
        domain = Domain(name="Comments")

        class Comment(Aggregate):
            name: str | None = field(max_length=100, sanitize=True, default=None)
            body: str | None = field(max_length=100, default=None)

        domain.register(Comment)

        domain.init(traverse=False)
        return domain, Comment

    def test_sanitize_true_escapes_and_unset_stores_raw(self):
        domain, Comment = self.build()

        with domain.domain_context():
            comment = Comment(name="<script>x</script>", body="<script>x</script>")

        assert comment.name == "&lt;script&gt;x&lt;/script&gt;"
        assert comment.body == "<script>x</script>"


class TestReservedFieldName:
    def test_replay_drops_an_assignment_to_a_reserved_name(self):
        domain = Domain(name="Ordering")

        class NoteAdded(Event, part_of="Order"):
            order_id: str = field(identifier=True)
            note: str | None = None

        domain.register(NoteAdded)

        class Order(Aggregate, event_sourced=True, reserved=["note"]):
            order_id: str = auto(identifier=True)

            @apply
            def note_added(self, event: NoteAdded):
                self.order_id = event.order_id
                self.note = event.note

        domain.register(Order)

        domain.init(traverse=False)

        with domain.domain_context():
            order = Order.from_events([NoteAdded(order_id="o1", note="hello")])

        assert order.order_id == "o1"
        assert not hasattr(order, "note")

    @pytest.mark.parametrize("name", ["", "_note"])
    def test_an_empty_or_private_reserved_name_raises(self, name):
        domain = Domain(name="Ordering")

        with pytest.raises(IncorrectUsageError, match="are not field names"):

            class Order(Aggregate, event_sourced=True, reserved=[name]):
                order_id: str = auto(identifier=True)

            domain.register(Order)

            domain.init(traverse=False)

    def test_reusing_a_reserved_name_raises(self):
        domain = Domain(name="Ordering")

        with pytest.raises(IncorrectUsageError, match="note"):

            class Order(Aggregate, event_sourced=True, reserved=["note"]):
                order_id: str = auto(identifier=True)
                note: str | None = None

            domain.register(Order)

            domain.init(traverse=False)


class TestRawIndexDialect:
    def test_an_unknown_dialect_raises_at_registration(self):
        domain = Domain(name="Messaging")

        class Outbox(Aggregate):
            data: str | None = None

        domain.register(Outbox)

        with pytest.raises(IncorrectUsageError, match="postgres"):

            class OutboxModel(
                DatabaseModel,
                part_of=Outbox,
                indexes=[
                    Index.from_sql(
                        "postgres",
                        "CREATE INDEX ix_data_gin ON outbox USING gin (data)",
                    )
                ],
            ):
                pass

            domain.register(OutboxModel)


def accepts_anything(**kwargs):
    return None


def rejects_with(message):
    def build(**kwargs):
        raise ValidationError({"items": [message]})

    return build


class TestAssertHelpersRemoved:
    @pytest.mark.parametrize(
        "name",
        ["assert_valid", "assert_invalid"],
    )
    def test_importing_the_old_helpers_raises(self, name):
        with pytest.raises(ImportError, match=name):
            exec(f"from protean.testing import {name}")

    def test_the_018_warning_category_is_gone(self):
        with pytest.raises(ImportError, match="RemovedInProtean018Warning"):
            from protean._deprecation import RemovedInProtean018Warning  # noqa: F401


class TestNonDictPositionalArgument:
    def test_the_section_links_to_the_0_19_section(self):
        page = PAGE.read_text(encoding="utf-8")

        assert "(v0-19.md#construction-takes-keyword-arguments-only)" in page

    def test_renamed_from_with_a_non_string_raises_type_error(self):
        with pytest.raises(TypeError, match="renamed_from"):
            FieldSpec(str, renamed_from=42)

    def test_renamed_from_with_an_empty_alias_still_raises_value_error(self):
        with pytest.raises(ValueError, match="renamed_from"):
            FieldSpec(str, renamed_from=[""])


class TestDatabaseModelOptionRemoved:
    def test_the_old_option_raises(self):
        domain = Domain(name="Accounts")

        with pytest.raises(ConfigurationError, match="database_model"):

            class User(Aggregate, database_model="UserModel"):
                email: str = field(max_length=255)

            domain.register(User)


PAGE = pathlib.Path(__file__).parents[4] / "docs/guides/migration/v0-18.md"

# The deprecations whose removal moved off 1.0.0 in 0.18, by registry slug.
MOVED_OFF_1_0 = (
    "dao_update",
    "queryset_update",
)

# These deprecations also moved off 1.0.0 in 0.18. Their APIs were removed in
# 0.19.0 and their registry entries with them, but the v0.18 guide still lists
# them, so their names and removal version are fixed here.
REMOVED_ENTRIES = (
    ("`is_event_sourced=` option alias", "0.19.0"),
    ("`published` option on a command", "0.19.0"),
    ("`@domain.email` element", "0.19.0"),
    ("`email_providers` config block", "0.19.0"),
    ("`Domain.get_email_provider()`", "0.19.0"),
    ("`Domain.send_email()`", "0.19.0"),
    ("`Method` field type", "0.19.0"),
    ("`Nested` field type", "0.19.0"),
    ("`pickled=` argument on `List`", "0.19.0"),
    ("`protean.utils.*` import shims", "0.19.0"),
)


def _removal_tables():
    """Map each bold removal version in the section to its table's first cells."""
    text = PAGE.read_text(encoding="utf-8")
    start = text.index("## Deprecations that named 1.0.0 now name 0.19.0 or 0.20.0")
    section = text[start : text.index("### How to find the code", start)]

    tables: dict[str, list[str]] = {}
    current = None
    for line in section.splitlines():
        headline = re.search(r"removed in \*\*(\d+\.\d+\.\d+)\*\*", line)
        if headline:
            current = tables.setdefault(headline.group(1), [])
        elif current is not None and line.startswith("| ") and "---" not in line:
            cell = line.split("|")[1].strip()
            if cell != "Deprecated":
                current.append(cell)
    return tables


class TestRemovalScheduleTables:
    def test_each_table_lists_exactly_the_entries_due_at_its_version(self):
        tables = _removal_tables()
        assert tables

        expected: dict[str, list[str]] = {}
        for slug in MOVED_OFF_1_0:
            entry = DEPRECATIONS[slug]
            expected.setdefault(entry.removal, []).append(entry.name)
        for name, removal in REMOVED_ENTRIES:
            expected.setdefault(removal, []).append(name)

        assert {v: sorted(names) for v, names in tables.items()} == {
            v: sorted(names) for v, names in expected.items()
        }
