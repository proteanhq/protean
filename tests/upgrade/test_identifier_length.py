"""The finding on a text identifier that has no ``max_length``."""

import json

import pytest

from protean.exceptions import ConfigurationError
from tests.support.upgrade_roles import (
    FUNCTION,
    INTEGER,
    ROLES,
    STRING,
    UUID,
    upgrade,
)

RULES = ROLES.parent / "report_rules"
CODE = "IDENTIFIER_NEEDS_MAX_LENGTH"
OLD = "OLD_FIELD_FUNCTION"
GUIDE = (
    "https://docs.proteanhq.com/reference/migration/v0-19/"
    "#a-key-str-field-needs-a-max_length"
)
HEAD = """
from protean import *
from protean.fields import Auto, Identifier, String, Text, auto, field
from enum import Enum
from vendor import unknown


class Size(Enum):
    SMALL = "small"


def next_id():
    return "x"


"""


def element(statement: str, base: str = "Aggregate") -> str:
    return f"{HEAD}class Thing({base}):\n    {statement}\n"


def findings(root, *args) -> dict[int, dict[str, str]]:
    """Return the codes and the fixes of ``--check`` by line, and refuse a code listed twice."""
    result = upgrade("--check", root, "--format", "json", *args)
    assert result.stdout, result.exception
    found: dict[int, dict[str, str]] = {}
    for entry in json.loads(result.stdout):
        at_line = found.setdefault(int(entry["element"].rpartition(":")[2]), {})
        assert entry["code"] not in at_line
        at_line[entry["code"]] = entry["remediation"]
    return found


def write(tmp_path, text: str, **configs: str):
    root = tmp_path / "project"
    root.mkdir()
    (root / "shop.py").write_text(text)
    for name, config in configs.items():
        (root / f"{name.strip('_')}.toml").write_text(config)
    return root


def last_line(tmp_path, text: str, **configs: str) -> dict[str, str]:
    """Return the codes and the fixes on the last line of a module."""
    root = write(tmp_path, text, **configs)
    return findings(root).get(len(text.splitlines()), {})


def fix(found: dict[str, str]) -> str:
    """Return the fix of a line whose only finding is this rule's."""
    assert set(found) == {CODE}
    assert found[CODE].startswith("Left unchanged: ")
    assert found[CODE].endswith(GUIDE)
    return found[CODE]


def test_each_marked_line_and_no_other(tmp_path):
    text = (RULES / "identifiers.py").read_text()
    lines = text.splitlines()
    expected = [n for n, line in enumerate(lines, 1) if line.endswith(f"# {CODE}")]
    assert expected
    root = write(tmp_path, text)
    first = findings(root)
    assert [line for line, codes in first.items() if CODE in codes] == expected
    assert all(OLD not in first[line] for line in expected)
    before = [lines[line - 1] for line in expected]
    upgrade(root)
    # The rewrite moves lines, so the second run compares their text.
    after = (root / "shop.py").read_text().splitlines()
    second = [line for line, codes in findings(root).items() if CODE in codes]
    assert [after[line - 1] for line in second] == before


class TestOldForm:
    @pytest.mark.parametrize(
        "statement, call",
        [
            (
                "x = Identifier(identifier=True, default=next_id)",
                "field(identifier=True, max_length=..., default_factory=next_id)",
            ),
            (
                "x = Identifier(True, default_factory=next_id, description='A')",
                "field(identifier=True, max_length=..., description='A', default_factory=next_id)",
            ),
            (
                "x = Auto(identifier=True, identity_strategy='function', identity_function=next_id)",
                "field(identifier=True, max_length=..., default_factory=next_id)",
            ),
            (
                "x = Auto(identifier=True, identity_strategy='function', identity_function='next_id')",
                "field(identifier=True, max_length=..., default_factory=...)",
            ),
            (
                "x = Auto(identifier=True, identity_strategy='function')",
                "field(identifier=True, max_length=..., default_factory=...)",
            ),
            (
                "x = String(identifier=True, init=False)",
                "field(identifier=True, max_length=..., init=False, default_factory=...)",
            ),
            (
                "x = String(identifier=True, max_length=None, required=True, unique=False)",
                "field(identifier=True, max_length=...)",
            ),
            (
                "x = Text(identifier=True, choices=('a', 'b'))",
                "field(identifier=True, max_length=..., choices=['a', 'b'])",
            ),
            (
                "x = String(identifier=True, error_messages={'invalid': 'No'})",
                "field(identifier=True, max_length=..., error_messages={\"type\": 'No'})",
            ),
            ("x = Identifier(unique=True)", "field(max_length=..., unique=True)"),
            (
                "x = Identifier(unique=True, default='a')",
                "field(max_length=..., unique=True, default='a')",
            ),
            (
                "x = Identifier(unique=True, default=next_id)",
                "field(max_length=..., unique=True, default_factory=next_id)",
            ),
            (
                "x = Identifier(unique=True, default_factory=next_id)",
                "field(max_length=..., unique=True, default_factory=next_id)",
            ),
        ],
    )
    def test_the_fix_gives_the_whole_call(self, tmp_path, statement, call):
        assert f"write `{call}` on" in fix(last_line(tmp_path, element(statement)))

    @pytest.mark.parametrize(
        "statement, note",
        [
            (
                "x = Identifier(identifier=True, default='7')",
                "An identifier refuses a constant default, so the caller passes the value or the field takes a `default_factory`.",
            ),
            (
                "x = Identifier(identifier=True, default=unknown)",
                "The pass cannot sort this default. When it is a function, add it as `default_factory=`.",
            ),
            (
                "x = Identifier(unique=True, default=unknown)",
                "Choose `default=` for a value or `default_factory=` for a function.",
            ),
            (
                "x = Identifier(unique=True)",
                "annotate it `str | None` and add `default=None`",
            ),
            (
                "x = String(identifier=True)",
                "The stored column holds 255 characters on the old form.",
            ),
        ],
    )
    def test_the_fix_says_what_the_author_must_know(self, tmp_path, statement, note):
        assert note in fix(last_line(tmp_path, element(statement)))

    def test_a_stored_name_is_listed_beside_the_length(self, tmp_path):
        statement = "x = String(identifier=True, choices=Size, referenced_as='y')"
        found = last_line(tmp_path, element(statement))
        stored_name = found.pop("OLD_REFERENCED_AS")
        assert stored_name.startswith("Left unchanged: ")
        note = "The new call leaves out `choices`, `referenced_as`, which it does not take."
        assert note in fix(found)

    def test_a_required_field_needs_no_none(self, tmp_path):
        found = last_line(
            tmp_path, element("x = Identifier(unique=True, required=True)")
        )
        assert "None" not in fix(found)

    @pytest.mark.parametrize(
        "statement",
        [
            "x = Identifier(identifier=True, identity_type=unknown, default=next_id)",
            "x = Identifier(identifier=unknown)",
            "x = String(identifier=True, **unknown)",
            "x = Identifier(True, identifier=True)",
            "x = Identifier(identifier=True, default='a', default_factory=next_id)",
            "x = Identifier(unique=True, choices=Size)",
            "x = Auto(unique=True)",
            "x = Auto(increment=unknown)",
            "x: 'Auto(increment=unknown)'",
            "x: 'String(identifier=True)'",
            "if True: x = String(identifier=True)",
        ],
    )
    def test_a_call_the_rule_cannot_read_keeps_its_finding(self, tmp_path, statement):
        assert set(last_line(tmp_path, element(statement))) == {OLD}

    @pytest.mark.parametrize(
        "base, reported",
        [
            ("Aggregate", True),
            ("Entity, part_of='Order'", True),
            ("Projection", True),
            ("Projection, cache=None", True),
            ("Projection, cache='default'", False),
            ("Projection, **OPTIONS", False),
            ("Command", False),
            ("Event", False),
            ("ValueObject", False),
            ("Unread", False),
        ],
    )
    def test_the_kind_of_the_class(self, tmp_path, base, reported):
        text = element("x = String(identifier=True)", base)
        assert (CODE in last_line(tmp_path, text)) is reported

    @pytest.mark.parametrize("kind", ["String", "Text", "Identifier"])
    @pytest.mark.parametrize("base", ["Command", "Event"])
    def test_a_unique_identifier_of_a_message_is_rewritten(self, tmp_path, base, kind):
        text = element(f"x = {kind}(identifier=True, unique=True)", base)
        root = write(tmp_path, text)
        assert CODE not in findings(root)[len(text.splitlines())]
        assert upgrade(root).exit_code == 0
        written = (root / "shop.py").read_text()
        assert "x: str = field(identifier=True, unique=True)" in written

    def test_a_message_identifier_left_for_another_reason(self, tmp_path):
        statement = "x = String(identifier=True, unique=True, default=unknown)"
        assert set(last_line(tmp_path, element(statement, "Command"))) == {OLD}

    def test_a_unique_identifier_of_a_cached_projection(self, tmp_path):
        text = element(
            "x = String(identifier=True, unique=True)", "Projection, cache='default'"
        )
        call = "field(identifier=True, max_length=..., unique=True)"
        assert f"`{call}`" in fix(last_line(tmp_path, text))

    @pytest.mark.parametrize(
        "bases, unique",
        [
            ("Aggregate", True),
            ("Aggregate, event_sourced=False", True),
            ("Aggregate, event_sourced=True", False),
            ("Aggregate, is_event_sourced=True", False),
            ("Entity, part_of=Ledger", False),
            ("Entity, part_of='Order'", True),
            ("ValueObject", False),
        ],
    )
    def test_a_class_that_refuses_unique(self, tmp_path, bases, unique):
        ledger = "class Ledger(Aggregate, event_sourced=True): ...\n"
        text = element("x = Identifier(unique=True)", bases)
        text = text.replace("class Thing", f"{ledger}class Thing")
        found = fix(last_line(tmp_path, text))
        call = f"field(max_length=...{', unique=True' if unique else ''})"
        assert f"`{call}`" in found
        assert ("The new call leaves out `unique`" in found) is not unique

    @pytest.mark.parametrize(
        "statements, unique",
        [
            (["class Thing(Base, event_sourced=True):"], False),
            (["class Thing(Base):"], True),
            (
                [
                    "class Ledger(Base, event_sourced=True): ...",
                    "class Thing(Part, part_of=Ledger):",
                ],
                False,
            ),
            (
                ["class Order(Base): ...", "class Thing(Part, part_of='Order'):"],
                True,
            ),
            (["class Thing(Address):"], False),
        ],
    )
    @pytest.mark.parametrize(
        "field, options, code",
        [
            ("Identifier(unique=True)", "max_length=...", CODE),
            ("Auto(increment=True)", "default_factory=...", "INCREMENT_REMOVED"),
        ],
    )
    def test_a_base_in_another_module_refuses_unique(
        self, tmp_path, statements, unique, field, options, code
    ):
        lines = [
            "from base import Address, Base, Part",
            *statements,
            f"    x = {field}",
        ]
        text = HEAD + "\n".join(lines) + "\n"
        root = write(tmp_path, text)
        (root / "base.py").write_text(
            "from protean import Aggregate, Entity, ValueObject\n"
            "class Base(Aggregate, abstract=True): ...\n"
            "class Part(Entity, abstract=True): ...\n"
            "class Address(ValueObject, abstract=True): ...\n"
        )
        found = findings(root / "shop.py")[len(text.splitlines())][code]
        assert f"`field({options}{', unique=True' if unique else ''})`" in found

    @pytest.mark.parametrize(
        "option, unique", [("", True), (", event_sourced=True", False)]
    )
    def test_a_subclass_refuses_unique(self, tmp_path, option, unique):
        text = (
            f"{HEAD}class Late(Thing{option}): ...\n"
            "class Thing(Aggregate, abstract=True):\n    x = Identifier(unique=True)\n"
        )
        call = f"field(max_length=...{', unique=True' if unique else ''})"
        assert f"`{call}`" in fix(last_line(tmp_path, text))

    def test_the_kind_of_a_base_in_another_module(self, tmp_path):
        text = f"{HEAD}from base import Base\nclass A(Base):\n    x = String(identifier=True)\n"
        root = write(tmp_path, text)
        (root / "base.py").write_text(
            "from protean import Aggregate\nclass Base(Aggregate): ...\n"
        )
        assert set(findings(root / "shop.py")[len(text.splitlines())]) == {CODE}

    @pytest.mark.parametrize(
        "option, codes",
        [
            ("Index('x')", {CODE}),
            ("Index('y')", {OLD}),
            ("Index(unknown)", {OLD}),
        ],
    )
    def test_an_index_of_a_subclass(self, tmp_path, option, codes):
        text = (
            f"{HEAD}class Late(Aggregate, indexes=[{option}]): ...\n"
            "class Thing(Aggregate):\n    x = Identifier()\n"
        ).replace("class Late(Aggregate,", "class Late(Thing,")
        found = last_line(tmp_path, text)
        assert codes <= set(found)
        assert (CODE in found) is (codes == {CODE})


class TestSettings:
    AUTO = element("x = Auto(identifier=True)")

    @pytest.mark.parametrize("name", ["domain", "_domain", "pyproject"])
    def test_each_config_file(self, tmp_path, name):
        root = write(tmp_path, self.AUTO)
        prefix = "[tool.protean]\n" if name == "pyproject" else ""
        file = {"_domain": ".domain"}.get(name, name)
        (root / f"{file}.toml").write_text(prefix + FUNCTION)
        found = findings(root)[len(self.AUTO.splitlines())]
        assert "`auto(identifier=True, max_length=...)`" in fix(found)

    def test_the_first_config_file_wins(self, tmp_path):
        root = write(tmp_path, self.AUTO, domain=FUNCTION)
        (root / ".domain.toml").write_text(STRING)
        assert CODE not in findings(root)[len(self.AUTO.splitlines())]

    def test_no_setting(self, tmp_path):
        assert set(last_line(tmp_path, self.AUTO)) == {OLD}

    @pytest.mark.parametrize("config", [INTEGER, UUID, FUNCTION + INTEGER])
    @pytest.mark.parametrize("kind", ["Auto", "Identifier"])
    def test_a_type_that_is_no_text(self, tmp_path, kind, config):
        text = element(f"x = {kind}(identifier=True)")
        found = last_line(tmp_path, text, domain=config)
        assert OLD in found
        assert CODE not in found

    @pytest.mark.parametrize(
        "statement, call",
        [
            ("x = Auto(identifier=True, identity_type='integer')", None),
            ("x = Auto(identifier=True, identity_strategy='uuid')", None),
            (
                "x = Auto(identifier=True, identity_strategy='function', identity_function=next_id)",
                "field(identifier=True, max_length=..., default_factory=next_id)",
            ),
            (
                "x = Identifier(identifier=True, default='7')",
                "field(identifier=True, max_length=...)",
            ),
            (
                "x = Auto(identifier=True, init=False)",
                "auto(identifier=True, max_length=..., init=False)",
            ),
        ],
    )
    def test_on_a_domain_with_a_function(self, tmp_path, statement, call):
        found = last_line(tmp_path, element(statement), domain=FUNCTION)
        if call is None:
            assert set(found) == {OLD}
        else:
            assert f"`{call}`" in fix(found)

    def test_own_text_type_on_an_integer_domain(self, tmp_path):
        text = element("x = Auto(identifier=True, identity_type='string')")
        found = last_line(tmp_path, text, domain=FUNCTION + INTEGER)
        call = "field(identifier=True, max_length=..., default_factory=...)"
        assert f"`{call}`" in fix(found)

    @pytest.mark.parametrize(
        "config, codes",
        [
            ('{"command_processing": "sync"}', {OLD}),
            ('{"identity_strategy": "function"}', {CODE}),
            ("make_config()", {OLD}),
        ],
    )
    def test_the_config_of_the_domain_call(self, tmp_path, config, codes):
        domain = f"from protean import Domain\ndomain = Domain(name='Shop', config={config})\n"
        text = domain + self.AUTO
        own = {"domain": FUNCTION} if "command" in config else {}
        assert set(last_line(tmp_path, text, **own)) == codes

    def test_an_unset_variable_stops_the_run(self, tmp_path, monkeypatch):
        monkeypatch.delenv("ID_STRATEGY", raising=False)
        root = write(tmp_path, self.AUTO, domain='identity_strategy = "${ID_STRATEGY}"')
        result = upgrade(root)
        assert isinstance(result.exception, ConfigurationError)
        assert "ID_STRATEGY" in str(result.exception)
        assert (root / "shop.py").read_text() == self.AUTO

    def test_an_unset_variable_of_another_key_is_not_read(self, tmp_path, monkeypatch):
        monkeypatch.delenv("DATABASE_URL", raising=False)
        config = 'database_uri = "${DATABASE_URL}"'
        assert set(last_line(tmp_path, self.AUTO, domain=config)) == {OLD}


class TestNewForm:
    @pytest.mark.parametrize(
        "statement, call",
        [
            (
                "x: str = field(identifier=True)",
                "field(identifier=True, max_length=...)",
            ),
            (
                'x: "str" = field(identifier=True, max_length=None, default_factory=next_id)',
                "field(identifier=True, max_length=..., default_factory=next_id)",
            ),
            ("x: str = auto(identifier=True)", "auto(identifier=True, max_length=...)"),
        ],
    )
    def test_reported(self, tmp_path, statement, call):
        found = last_line(tmp_path, element(statement), domain=FUNCTION)
        assert f"`{call}`" in fix(found)

    @pytest.mark.parametrize(
        "statement",
        [
            "x: str = field(identifier=True, max_length=20)",
            "x: int = field(identifier=True)",
            "x: str = field(unique=True)",
            "x: str = field(identifier=True, **unknown)",
            "x: str = auto()",
            "x: str = make(identifier=True)",
            "x: str",
            "x: unknown = field(identifier=True)",
            "x: Missing = field(identifier=True)",
            "x: Size = field(identifier=True)",
            "x: 'not a type' = field(identifier=True)",
        ],
    )
    def test_not_reported(self, tmp_path, statement):
        assert last_line(tmp_path, element(statement), domain=FUNCTION) == {}

    @pytest.mark.parametrize(
        "alias, reported",
        [
            ("type OrderId = str", True),
            ("OrderId = str", True),
            ("OrderId = 'str'", True),
            ("type Text_ = str\ntype OrderId = Text_", True),
            ("from ids import OrderId", True),
            ("type OrderId = int", False),
            ("type OrderId = OrderId", False),
            ("type OrderId = Annotated[str, field(max_length=9)]", False),
            ("OrderId: TypeAlias", False),
            ("OrderId = str\nOrderId = int", False),
        ],
    )
    def test_an_alias_of_text(self, tmp_path, alias, reported):
        text = element("x: OrderId = field(identifier=True)")
        text = text.replace("class Thing", f"{alias}\n\n\nclass Thing")
        root = write(tmp_path, text)
        (root / "ids.py").write_text("type OrderId = str\n")
        found = findings(root / "shop.py").get(len(text.splitlines()), {})
        assert (CODE in found) is reported

    def test_a_long_chain_of_aliases_does_not_stop_the_scan(self, tmp_path):
        chain = "\n".join(f"type Id{n} = Id{n - 1}" for n in range(1, 300))
        text = element("x: Id299 = field(identifier=True)")
        text = text.replace("class Thing", f"type Id0 = str\n{chain}\nclass Thing")
        assert last_line(tmp_path, text) == {}

    def test_the_generated_uuid_needs_no_length(self, tmp_path):
        assert last_line(tmp_path, element("x: str = auto(identifier=True)")) == {}

    def test_a_command_has_no_column(self, tmp_path):
        text = element("x: str = field(identifier=True)", "Command")
        assert last_line(tmp_path, text) == {}

    def test_settings_are_read_only_for_a_generated_text_key(
        self, tmp_path, monkeypatch
    ):
        """A project whose identity value names an unset variable still runs."""
        monkeypatch.delenv("ID_STRATEGY", raising=False)
        config = 'identity_strategy = "${ID_STRATEGY}"'
        text = element("x: str = field(identifier=True)")
        fix(last_line(tmp_path, text, domain=config))
