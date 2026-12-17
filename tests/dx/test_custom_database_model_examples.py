"""The custom-database-model configuration the aggregate and projection skills teach.

``test_examples.py`` runs only the pack's assets. Every shipped asset
imports core only. A custom database model needs SQLAlchemy. SQLAlchemy comes
with the ``sqlite`` and ``postgresql`` extras, and a plain
``pip install protean`` leaves it out. SQLAlchemy is a dev dependency, so these
tests can run the configuration.

Each test runs the fenced ``python`` block from the reference page. A page fails
here in three cases: its code is not valid Python, it names a column that no
field backs, or it uses the rejected ``database_model=`` element option. A copy
of the snippet kept in
this file would still pass after the page broke.

The page is a fragment: it assumes a ``domain``, the element bases and the field
types are in scope, as the rest of the page does. The namespace below supplies
only those names. The snippet's own imports, class statements and columns all
have to work.

Two tests check the framework behaviour behind the pages' instructions. An
element class rejects a ``database_model`` class keyword, and a column with no
matching field is rejected.
"""

import re
from pathlib import Path

import pytest
from sqlalchemy import Column, Text

import protean
from protean import Aggregate, DatabaseModel, dx
from protean.domain import Domain
from protean.exceptions import ConfigurationError, IncorrectUsageError
from protean.fields import Decimal, Float, HasMany, Identifier, Integer, String

# These build their own domains and read package data; they never touch the
# autouse ``test_domain`` fixture, so skip it and its initialization cost.
pytestmark = pytest.mark.no_test_domain

PACK_ROOT = Path(str(dx.pack_files()))
REFERENCES = PACK_ROOT / dx.SKILLS_DIR

AGGREGATE_PAGE = "aggregate/references/configuration.md"
ENTITY_PAGE = "entity/references/configuration.md"
PROJECTION_PAGE = "projection/references/configuration-options.md"
PAGE_MODULE = "reference_page"

# These element classes reject a `database_model` class keyword.
#
# The pattern matches `database_model=` anywhere in the class statement, because
# another keyword such as `part_of=` can come first. `[^)]*` spans newlines, so a
# class statement broken over several lines matches too.
REJECTED_CALL = re.compile(
    r"class\s+\w+\(\s*(?:Aggregate|Entity|Projection)\b[^)]*\bdatabase_model\s*="
)

# A backticked `database_model` names the element option, in prose or in a
# table row.
BARE_OPTION_MENTION = re.compile(r"`database_model`")

if not PACK_ROOT.is_dir():
    pytest.skip(
        "DX pack is not unpacked on disk; the reference pages are read by path",
        allow_module_level=True,
    )


def _snippet(page: str, heading: str) -> str:
    """Return the first fenced ``python`` block under ``heading`` on ``page``.

    The lookup goes by heading, so a page that gains or loses another example
    still yields the same block. A renamed or deleted section fails here.
    """
    text = (REFERENCES / page).read_text()

    assert heading in text, f"{page} no longer has the section `{heading}`"
    after = text.split(heading, 1)[1]

    _, fence, rest = after.partition("```python\n")
    assert fence, f"{page} section `{heading}` has no python example to run"
    snippet, closing, _ = rest.partition("```")
    assert closing, f"{page} section `{heading}` has an unterminated code fence"

    return snippet


def _python_blocks(page: str) -> list[str]:
    """Return every fenced ``python`` block on ``page``."""
    text = (REFERENCES / page).read_text()
    return [part.split("```", 1)[0] for part in text.split("```python\n")[1:]]


def _sqlite_domain() -> Domain:
    """Return a domain on the SQLAlchemy SQLite provider.

    A custom model is provider-specific, so the memory provider that the other
    examples use cannot run it.
    """
    domain = Domain(name="CustomModel")
    domain.config["databases"]["default"] = {
        "provider": "sqlite",
        "database_uri": "sqlite:///:memory:",
    }
    return domain


def _run(snippets: list[str], domain: Domain, **scope) -> dict:
    """Execute page snippets in one shared namespace, and return it.

    The namespace starts with the element bases. ``domain`` registers each
    element class the snippets declare, in the order they declare it.
    """
    namespace = {name: getattr(protean, name) for name in protean.__all__}
    namespace.update(scope, domain=domain, __name__=PAGE_MODULE)
    for snippet in snippets:
        exec(compile(snippet, "<reference-page>", "exec"), namespace)
    # A snippet runs in no domain's folder, so no init() traversal finds its
    # classes.
    for value in list(namespace.values()):
        if (
            isinstance(value, type)
            and value.__module__ == PAGE_MODULE
            and hasattr(value, "element_type")
        ):
            domain.register(value)
    return namespace


class TestAggregateCustomDatabaseModel:
    def test_the_pages_snippet_runs_and_selects_the_custom_model(self):
        domain = _sqlite_domain()

        namespace = _run(
            [_snippet(AGGREGATE_PAGE, "### Custom database models")],
            domain=domain,
            String=String,
        )

        assert "CustomUserModel" in namespace, (
            "the page's example no longer registers a custom database model"
        )

        domain.init(traverse=False)
        with domain.domain_context():
            model = domain.repository_for(namespace["User"])._database_model

            # `schema_name` on the model sets the table, so the aggregate's own
            # default name ("user") is not what is created.
            assert model.__tablename__ == "users"
            # The declared column is the custom one, not an auto-generated String.
            assert isinstance(model.__table__.c.email.type, Text)
            assert model.__table__.c.email.unique is True
            # Protean still fills in the fields the model left alone.
            assert "full_name" in model.__table__.c

    def test_the_class_keyword_is_rejected(self):
        # Passing the model as a class keyword of the aggregate raises. The model
        # declares `part_of` itself instead.
        class DetachedUserModel(DatabaseModel):
            email = Column(Text, unique=True)

        with pytest.raises(ConfigurationError) as exc:

            class User(Aggregate, database_model=DetachedUserModel):
                email: String(required=True, max_length=255)

        assert "database_model" in str(exc.value)

    def test_a_column_with_no_matching_field_is_rejected(self):
        # ``AGGREGATE_PAGE`` states this rule for every custom model.
        domain = _sqlite_domain()

        class User(Aggregate):
            email: String(required=True, max_length=255)

        domain.register(User)

        with pytest.raises(IncorrectUsageError) as exc:

            class CustomUserModel(DatabaseModel, part_of=User, schema_name="users"):
                user_id = Column(Text)

            domain.register(CustomUserModel)

        assert "user_id" in str(exc.value)


class TestEntityCustomDatabaseModel:
    def test_the_pages_snippet_runs_and_selects_the_custom_model(self):
        domain = _sqlite_domain()

        namespace = _run(
            [_snippet(ENTITY_PAGE, "### Custom database models")],
            domain=domain,
            String=String,
            Integer=Integer,
            Float=Float,
            Identifier=Identifier,
            Decimal=Decimal,
        )

        assert "LineItemModel" in namespace, (
            "the page's example no longer registers a custom database model"
        )

        # The snippet's entity says `part_of="Order"`, so an Order aggregate has
        # to exist for the string to resolve at init.
        line_item = namespace["LineItem"]

        class Order(Aggregate):
            items: HasMany(line_item)

        domain.register(Order)

        domain.init(traverse=False)
        with domain.domain_context():
            model = domain.repository_for(line_item)._database_model

            assert model.__tablename__ == "order_items"
            assert isinstance(model.__table__.c.product_id.type, Text)
            # Protean still fills in the other fields and the key back to Order.
            assert {"quantity", "unit_price", "order_id"} <= set(
                model.__table__.c.keys()
            )


class TestProjectionCustomDatabaseModel:
    def test_the_pages_snippet_runs_and_selects_the_custom_model(self):
        domain = _sqlite_domain()

        # The custom-model snippet builds on the projection the page defines
        # further up, so both run in one namespace, in page order.
        namespace = _run(
            [
                _snippet(PROJECTION_PAGE, "### Database provider (default)"),
                _snippet(PROJECTION_PAGE, "### Custom database models"),
            ],
            domain=domain,
            Identifier=Identifier,
            String=String,
        )

        assert "CustomInventoryModel" in namespace, (
            "the page's example no longer registers a custom database model"
        )

        domain.init(traverse=False)
        with domain.domain_context():
            projection = namespace["ProductInventory"]
            model = domain.repository_for(projection)._database_model

            assert model.__tablename__ == "inventory"
            assert isinstance(model.__table__.c.name.type, Text)
            assert "product_id" in model.__table__.c


# The snippet tests above cover only the three sections that teach a custom
# model. A `database_model=` element option fails at registration, so the tests
# below read every markdown page in the pack. The option has appeared in a
# projection option table and in an entity page's example.
class TestNoPageTeachesTheRejectedOption:
    def test_no_code_block_passes_the_model_to_an_element_class(self):
        offenders = []
        for page in sorted(REFERENCES.rglob("*.md")):
            for block in _python_blocks(page.relative_to(REFERENCES).as_posix()):
                offenders.extend(
                    f"{page.relative_to(REFERENCES)}: {match.group(0).strip()}"
                    for match in REJECTED_CALL.finditer(block)
                )

        assert not offenders, (
            "these examples pass a model to an element class, which rejects "
            "it; declare `class <Name>(DatabaseModel, part_of=...)` "
            "instead:\n" + "\n".join(offenders)
        )

    def test_no_option_table_advertises_database_model(self):
        # A summary table is the first thing an agent reads, so a row here
        # outranks any warning further down the page.
        offenders = [
            page.relative_to(REFERENCES).as_posix()
            for page in sorted(REFERENCES.rglob("*.md"))
            if "| `database_model` |" in page.read_text()
        ]

        assert not offenders, (
            "these option tables list `database_model` as a supported option, "
            f"but element classes reject it:\n{offenders}"
        )

    def test_no_prose_names_a_database_model_option(self):
        # The code-block check reads only code blocks. A skill page has stated in
        # prose that the option exists.
        offenders = [
            f"{page.relative_to(PACK_ROOT).as_posix()}: {line.strip()}"
            for page in sorted(PACK_ROOT.rglob("*.md"))
            for line in page.read_text().splitlines()
            if BARE_OPTION_MENTION.search(line)
        ]

        assert not offenders, (
            "these lines name a `database_model` element option, which the "
            "element classes reject:\n" + "\n".join(offenders)
        )
