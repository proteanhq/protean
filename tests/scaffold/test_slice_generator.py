from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from typer.testing import CliRunner

from protean.cli import app
from protean.scaffold import ChangePlan, CreateFileOperation
from protean.scaffold.add_plan import plan_add_slice
from protean.scaffold.model_parser import parse_model
from protean.scaffold.slice_generator import (
    IRField,
    SliceElement,
    SliceFragment,
    SliceGeneratorError,
    SliceProjector,
    _derive_projection,
    generate_slice_plan,
    split_words,
)
from tests.support.project_tests import passed_count, project_env, run_tests_in

pytestmark = [
    pytest.mark.no_test_domain,
    pytest.mark.usefixtures("no_git_call_per_rendered_file"),
]

# Field entries in the event model grammar's exact field vocabulary (ADR-0041).
_STR_100 = IRField(kind="standard", type="String", required=True, max_length=100)
_STR_PLAIN = IRField(kind="standard", type="String", required=True)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("order_item", ["order", "item"]),
        ("orderItem", ["order", "Item"]),
        ("OrderItem", ["Order", "Item"]),
        ("Order", ["Order"]),
        ("XMLHttp", ["XML", "Http"]),
        ("HTTPServer", ["HTTP", "Server"]),
        ("HTTPS", ["HTTPS"]),
        ("__", []),
    ],
)
def test_split_words_splits_on_underscores_and_case_changes(name, expected):
    """``add`` and the generator share this helper, so both derive the same class name and slug."""
    assert split_words(name) == expected


def _content_for(plan, suffix: str) -> str:
    op = next(
        op
        for op in plan.operations
        if isinstance(op, CreateFileOperation) and op.path.endswith(suffix)
    )
    return op.content


def _plan(fragment: SliceFragment, package: str = "myproj") -> ChangePlan:
    """Plan the slice for a project with no config file, so the defaults apply."""
    with TemporaryDirectory() as project_root:
        return generate_slice_plan(fragment, package, project_root=project_root)


def _valid_fragment() -> SliceFragment:
    """Return the grammar ADR's Order slice (ADR-0041) with the read side left out."""
    return SliceFragment(
        aggregate=SliceElement("Order", {"name": _STR_100}),
        command=SliceElement("CreateOrder", {"name": _STR_100}),
        event=SliceElement("OrderCreated", {"order_id": _STR_PLAIN, "name": _STR_100}),
    )


def _aligned_fragment(fields) -> SliceFragment:
    """Return the Order slice with one field map on the aggregate, command and event.

    The generator requires the command to carry the aggregate's fields. It also
    requires each non-id event field to be an aggregate field. A test that varies the
    fields therefore varies them on all three.
    """
    return SliceFragment(
        aggregate=SliceElement("Order", dict(fields)),
        command=SliceElement("CreateOrder", dict(fields)),
        event=SliceElement(
            "OrderCreated",
            {"order_id": _STR_PLAIN, **fields},
        ),
    )


def test_default_fragment_reproduces_plan_add_slice(tmp_path):
    """Both sides call ``generate_slice_plan``, so this checks that their fragments match.

    ``tests/scaffold/test_add_plan.py`` checks the rendered files against a golden
    copy of the ``add`` output.
    """
    package_dir = tmp_path / "proj" / "src" / "myproj"
    package_dir.mkdir(parents=True)
    (package_dir / "domain.py").write_text(
        "from protean.domain import Domain\n\nmyproj = Domain(name='myproj')\n"
    )

    via_add = plan_add_slice(str(tmp_path / "proj"), "aggregate", "Order")
    via_generator = _plan(_valid_fragment())

    assert via_add.description == via_generator.description
    assert [(op.path, op.content, op.ownership) for op in via_add.operations] == [
        (op.path, op.content, op.ownership) for op in via_generator.operations
    ]


def test_generate_slice_plan_touches_no_files(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    plan = generate_slice_plan(_valid_fragment(), "myproj", project_root=tmp_path)

    assert plan.operations
    assert list(tmp_path.iterdir()) == []


def test_rich_fragment_is_reflected_in_every_file(tmp_path):
    """The fragment covers every supported primitive type and both constraints."""
    fields = {
        "title": IRField(kind="standard", type="String", required=True, max_length=200),
        "views": IRField(kind="standard", type="Integer", required=True),
        "rating": IRField(kind="standard", type="Float", required=True),
        "published": IRField(kind="standard", type="Boolean", required=True),
        "published_on": IRField(kind="standard", type="Date", required=True),
        "created_at": IRField(kind="standard", type="DateTime", required=True),
    }
    event_fields = {"article_id": _STR_PLAIN, **fields}
    fragment = SliceFragment(
        aggregate=SliceElement("Article", dict(fields)),
        command=SliceElement("CreateArticle", dict(fields)),
        event=SliceElement("ArticleCreated", event_fields),
    )

    plan = _plan(fragment, "blog")

    base = _content_for(plan, "aggregate_base.py")
    assert "title: str = field(max_length=200)" in base
    assert "views: int" in base
    assert "rating: float" in base
    assert "published: bool" in base
    assert "published_on: date" in base
    assert "created_at: datetime" in base
    assert "from datetime import date, datetime" in base
    assert "from typing import Self" in base
    assert "from pydantic import Field" not in base
    assert "from protean.fields import auto, field" in base

    # The create factory parameter reads ``title: str``. The field declaration
    # itself uses ``field``.
    assert "views: int" in base
    assert "title: str" in base
    assert "article_id=article.article_id," in base
    assert "title=article.title," in base

    assert "title: str = field(max_length=200)" in _content_for(plan, "commands.py")
    assert "article_id: ArticleId\n" in _content_for(plan, "events.py")

    handler = _content_for(plan, "command_handlers.py")
    assert "Article.create(" in handler
    assert "title=command.title" in handler

    for op in plan.operations:
        assert isinstance(op, CreateFileOperation)
        compile(op.content, op.path, "exec")


def test_write_side_only_fragment_derives_the_default_read_side(tmp_path):
    fragment = SliceFragment(
        aggregate=SliceElement("Order", {"name": _STR_100}),
        command=SliceElement("CreateOrder", {"name": _STR_100}),
        event=SliceElement("OrderCreated", {"order_id": _STR_PLAIN, "name": _STR_100}),
    )

    plan = _plan(fragment)

    projection = _content_for(plan, "projection.py")
    assert "class OrderSummary(Projection):" in projection
    # The surfaced id is the projection's identity key.
    assert "order_id: OrderId = field(identifier=True, max_length=36)" in projection
    assert "name: str = field(max_length=100)" in projection

    projectors = _content_for(plan, "projectors.py")
    assert (
        "class OrderProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):"
    ) in projectors
    assert "@on(OrderCreated)" in projectors
    assert "order_id=event.order_id," in projectors

    for op in plan.operations:
        assert isinstance(op, CreateFileOperation)
        compile(op.content, op.path, "exec")


def test_explicit_read_side_is_honored(tmp_path):
    fragment = SliceFragment(
        aggregate=SliceElement("Order", {"name": _STR_100}),
        command=SliceElement("CreateOrder", {"name": _STR_100}),
        event=SliceElement("OrderCreated", {"order_id": _STR_PLAIN, "name": _STR_100}),
        projection=SliceElement(
            "OrderView",
            {
                "order_id": IRField(kind="standard", type="String", identifier=True),
                "name": _STR_100,
            },
        ),
        projector=SliceProjector(
            name="OrderViewProjector", for_="OrderView", consumes="OrderCreated"
        ),
    )

    plan = _plan(fragment)

    assert "class OrderView(Projection):" in _content_for(plan, "projection.py")
    projectors = _content_for(plan, "projectors.py")
    assert (
        "class OrderViewProjector(Projector, projector_for=OrderView, aggregates=[Order]):"
    ) in projectors

    for op in plan.operations:
        assert isinstance(op, CreateFileOperation)
        compile(op.content, op.path, "exec")


def _fragment_named(name: str) -> SliceFragment:
    slug = "_".join(word.lower() for word in split_words(name))
    return SliceFragment(
        aggregate=SliceElement(name, {"name": _STR_100}),
        command=SliceElement(f"Create{name}", {"name": _STR_100}),
        event=SliceElement(
            f"{name}Created", {f"{slug}_id": _STR_PLAIN, "name": _STR_100}
        ),
    )


@pytest.mark.parametrize(
    ("name", "header"),
    [
        (
            "WarehouseShipment",
            (
                "class WarehouseShipmentProjector(\n"
                "    Projector, projector_for=WarehouseShipmentSummary, "
                "aggregates=[WarehouseShipment]\n"
                "):"
            ),
        ),
        (
            "InternationalWarehouseShipment",
            (
                "class InternationalWarehouseShipmentProjector(\n"
                "    Projector,\n"
                "    projector_for=InternationalWarehouseShipmentSummary,\n"
                "    aggregates=[InternationalWarehouseShipment],\n"
                "):"
            ),
        ),
    ],
)
def test_projector_header_too_long_for_one_line_wraps_its_bases(name, header):
    plan = _plan(_fragment_named(name))

    assert header in _content_for(plan, "projectors.py")


@pytest.mark.parametrize("name", ["Order", "WarehouseShipment"])
def test_generated_modules_are_already_formatted(name):
    """``ruff format`` leaves every generated module unchanged.

    ``WarehouseShipment`` is long enough to wrap the projector's class statement and
    the handler's signature.
    """
    pytest.importorskip("ruff")
    plan = _plan(_fragment_named(name))

    assert plan.operations
    for op in plan.operations:
        result = subprocess.run(
            [sys.executable, "-m", "ruff", "format", "--isolated", "--diff", "-"],
            input=op.content,
            capture_output=True,
            check=False,
            text=True,
        )
        assert result.returncode == 0, f"{op.path}:\n{result.stdout}"


def test_unsupported_field_type_raises(tmp_path):
    """Rendering a type the generator does not support would emit code that does not compile."""
    fragment = SliceFragment(
        aggregate=SliceElement(
            "Order",
            {"price": IRField(kind="standard", type="Decimal", required=True)},
        ),
        command=SliceElement("CreateOrder", {"name": _STR_100}),
        event=SliceElement("OrderCreated", {"order_id": _STR_PLAIN}),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    message = str(exc_info.value)
    assert "Decimal" in message and "price" in message


@pytest.mark.parametrize("field_type", [["String"], None, 7])
def test_field_type_that_is_not_a_string_raises(field_type):
    """``IRField`` is a plain dataclass, so a malformed mapping can put anything in ``type``.

    An unhashable type would raise ``TypeError`` in the supported-type lookup. The
    generator's own error tells the author what is wrong with the model.
    """
    fragment = _aligned_fragment(
        {"price": IRField(kind="standard", type=field_type, required=True)}
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "price" in str(exc_info.value)


def test_command_missing_an_aggregate_field_raises():
    """The generated handler calls ``create()`` with every aggregate field read off the command.

    The handler renders ``command.code`` for a field the command does not carry.
    That line fails as soon as the command is dispatched.
    """
    fragment = SliceFragment(
        aggregate=SliceElement("Order", {"name": _STR_100, "code": _STR_PLAIN}),
        command=SliceElement("CreateOrder", {"name": _STR_100}),
        event=SliceElement("OrderCreated", {"order_id": _STR_PLAIN, "name": _STR_100}),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "'code'" in str(exc_info.value)


def test_command_field_the_aggregate_does_not_declare_raises():
    """The handler passes only the aggregate's fields to ``create()``.

    A command field the aggregate does not declare is a value the author wrote, and the
    slice would drop it silently.
    """
    fragment = SliceFragment(
        aggregate=SliceElement("Order", {"name": _STR_100}),
        command=SliceElement("CreateOrder", {"name": _STR_100, "coupon": _STR_PLAIN}),
        event=SliceElement("OrderCreated", {"order_id": _STR_PLAIN, "name": _STR_100}),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "'coupon'" in str(exc_info.value)


def test_event_field_the_aggregate_does_not_declare_raises():
    """The create factory reads every event field except the surfaced id off the aggregate.

    The factory renders ``order.total`` for an event field the aggregate does not
    declare. The factory then fails as soon as it creates the aggregate.
    """
    fragment = SliceFragment(
        aggregate=SliceElement("Order", {"name": _STR_100}),
        command=SliceElement("CreateOrder", {"name": _STR_100}),
        event=SliceElement(
            "OrderCreated",
            {"order_id": _STR_PLAIN, "name": _STR_100, "total": _STR_PLAIN},
        ),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "'total'" in str(exc_info.value)


def test_event_carrying_fewer_fields_than_the_aggregate_is_accepted():
    fragment = SliceFragment(
        aggregate=SliceElement("Order", {"name": _STR_100, "code": _STR_PLAIN}),
        command=SliceElement("CreateOrder", {"name": _STR_100, "code": _STR_PLAIN}),
        event=SliceElement("OrderCreated", {"order_id": _STR_PLAIN}),
    )

    base = _content_for(_plan(fragment), "aggregate_base.py")

    assert "order_id=order.order_id," in base
    assert "code=order.code" not in base


def test_event_without_surfaced_id_raises(tmp_path):
    """The create factory sets the event's surfaced ``<slug>_id`` from the aggregate's id."""
    fragment = SliceFragment(
        aggregate=SliceElement("Order", {"name": _STR_100}),
        command=SliceElement("CreateOrder", {"name": _STR_100}),
        event=SliceElement("OrderCreated", {"name": _STR_100}),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "order_id" in str(exc_info.value)


def _fragment_with(**overrides) -> SliceFragment:
    parts = {
        "aggregate": SliceElement("Order", {"name": _STR_100}),
        "command": SliceElement("CreateOrder", {"name": _STR_100}),
        "event": SliceElement(
            "OrderCreated", {"order_id": _STR_PLAIN, "name": _STR_100}
        ),
    }
    parts.update(overrides)
    return SliceFragment(**parts)


@pytest.mark.parametrize(
    ("field_name", "role"),
    [
        ("create", "aggregate"),
        ("cls", "aggregate"),
        ("raise_", "aggregate"),
        ("to_dict", "aggregate"),
        ("Meta", "event"),
        ("copy", "command"),
    ],
)
def test_reserved_field_name_raises(field_name, role):
    """A field named for a framework member or a generated symbol shadows it.

    The slice then cannot create or project. The generator rejects the fragment before
    it renders a broken class.

    - ``create`` replaces the generated factory.
    - ``cls`` collides with the factory's first parameter.
    - ``raise_`` and ``to_dict`` shadow ``Aggregate`` members.
    - ``Meta`` fails at class creation once a developer gives the field a default.
    - ``copy`` shadows a pydantic method.
    """
    element = {
        "aggregate": SliceElement("Order", {field_name: _STR_100}),
        "command": SliceElement("CreateOrder", {field_name: _STR_100}),
        "event": SliceElement(
            "OrderCreated", {"order_id": _STR_PLAIN, field_name: _STR_100}
        ),
    }[role]

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(_fragment_with(**{role: element}))

    assert field_name in str(exc_info.value)
    assert "reserved" in str(exc_info.value)


def test_underscore_field_name_raises():
    """The framework and pydantic reserve names that start with an underscore."""
    fragment = _fragment_with(aggregate=SliceElement("Order", {"_name": _STR_100}))

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "_name" in str(exc_info.value)


@pytest.mark.parametrize("bad_name", ["class", "order-id", "2nd", ""])
def test_unusable_field_name_raises(bad_name):
    """The generator writes a field name into the generated class as written.

    A keyword, or a name that is not an identifier, would fail to compile.
    """
    fragment = _fragment_with(aggregate=SliceElement("Order", {bad_name: _STR_100}))

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "usable Python name" in str(exc_info.value)


def test_unusable_element_name_raises():
    """An element name becomes a class name and an import, so the field-name rule applies."""
    fragment = _fragment_with(command=SliceElement("Create-Order", {"name": _STR_100}))

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "Create-Order" in str(exc_info.value)


@pytest.mark.parametrize("clashing_name", ["OrderCreated", "OrderBase"])
def test_duplicate_class_name_raises(clashing_name):
    """The slice's classes share one package, so two of them cannot share a name.

    The command handler and the projector import several of them into one module.
    ``OrderBase`` is the generated aggregate base, so the slice defines that name too.
    """
    fragment = _fragment_with(
        command=SliceElement(clashing_name, {"name": _STR_100}),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert clashing_name in str(exc_info.value)


@pytest.mark.parametrize(
    "id_field",
    [
        IRField(kind="standard", type="Integer", required=True),
        IRField(kind="standard", type="String", required=True, max_length=20),
        IRField(kind="standard", type="DateTime", required=True),
    ],
)
def test_event_id_that_cannot_hold_the_aggregate_id_raises(id_field):
    """The create factory assigns the aggregate's id, a UUID string, to the event's ``<slug>_id``.

    A non-string field cannot hold that value. A String field bounded below 36
    characters cannot hold it either.
    """
    fragment = _fragment_with(
        event=SliceElement("OrderCreated", {"order_id": id_field, "name": _STR_100}),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert (
        "Declare 'order_id' as a string with no max_length or a max_length of 36 "
        "or more." in str(exc_info.value)
    )


def test_event_id_as_a_string_long_enough_for_the_id_is_accepted():
    """Under the event model grammar (ADR-0041), any string field may take a ``max_length``.

    The create factory assigns a 36-character UUID string, so the generator rejects
    only a bound below 36.
    """
    fragment = _fragment_with(
        event=SliceElement(
            "OrderCreated",
            {
                "order_id": IRField(
                    kind="standard", type="String", required=True, max_length=36
                ),
                "name": _STR_100,
            },
        ),
    )

    plan = _plan(fragment)

    assert "order_id: OrderId = field(max_length=36)" in _content_for(plan, "events.py")


@pytest.mark.parametrize(
    ("projection_fields", "reason"),
    [
        ({"order_id": _STR_PLAIN, "name": _STR_100}, "no key at all"),
        (
            {
                "order_id": _STR_PLAIN,
                "name": IRField(kind="standard", type="String", identifier=True),
            },
            "the key on the wrong field",
        ),
        (
            {
                "order_id": IRField(kind="standard", type="String", identifier=True),
                "name": IRField(kind="standard", type="String", identifier=True),
            },
            "two keys",
        ),
    ],
)
def test_explicit_projection_without_the_surfaced_key_raises(projection_fields, reason):
    """A projection is keyed on exactly one field, the surfaced ``<slug>_id`` (ADR-0041).

    The framework adds an ``id`` key to a projection that marks none. That key, or a
    key on any other field, makes the projector read the projection by the wrong value.
    """
    fragment = _fragment_with(
        projection=SliceElement("OrderView", projection_fields),
        projector=SliceProjector(
            name="OrderViewProjector", for_="OrderView", consumes="OrderCreated"
        ),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "OrderView" in str(exc_info.value), reason


def _fragment_keyed_on(key: IRField) -> SliceFragment:
    return _fragment_with(
        projection=SliceElement("OrderView", {"order_id": key, "name": _STR_100}),
        projector=SliceProjector(
            name="OrderViewProjector", for_="OrderView", consumes="OrderCreated"
        ),
    )


@pytest.mark.parametrize(
    ("key", "declaration"),
    [
        (
            IRField(kind="standard", type="String", identifier=True),
            "order_id: OrderId = field(identifier=True, max_length=36)",
        ),
        (
            IRField(kind="standard", type="String", identifier=True, max_length=36),
            "order_id: OrderId = field(identifier=True, max_length=36)",
        ),
    ],
    ids=["string-unbounded", "string-bound-36"],
)
def test_projection_key_that_holds_the_aggregate_id_is_accepted(key, declaration):
    """A flagged ``String`` key that fits a UUID renders as the projection's identifier."""
    plan = _plan(_fragment_keyed_on(key))

    assert declaration in _content_for(plan, "projection.py")


def test_projection_key_too_short_for_the_aggregate_id_raises():
    key = IRField(kind="standard", type="String", identifier=True, max_length=35)

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(_fragment_keyed_on(key))

    message = str(exc_info.value)
    assert "cannot hold the aggregate's id" in message
    assert (
        "Declare 'order_id' as string(key) with no max_length or a max_length of 36 "
        "or more." in message
    )


def test_projection_key_without_the_flag_raises():
    key = IRField(kind="standard", type="String", required=True)

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(_fragment_keyed_on(key))

    assert "marks none" in str(exc_info.value)


def test_derived_projection_key_is_a_flagged_string():
    fragment = _fragment_with()
    event = fragment.event

    projection = _derive_projection(event, "Order", "order")

    assert projection.fields["order_id"] == IRField(
        kind="standard", type="String", identifier=True
    )
    rendered = _content_for(_plan(fragment), "projection.py")
    assert "order_id: OrderId = field(identifier=True, max_length=36)" in rendered


def test_slug_that_is_not_a_usable_name_raises():
    """The slug is a local variable, a method suffix and the id-field prefix.

    It has to be a usable Python name even when the aggregate name is one. ``class_``
    is a valid element name whose slug is the keyword ``class``.
    """
    fragment = SliceFragment(
        aggregate=SliceElement("class_", {"name": _STR_100}),
        command=SliceElement("CreateThing", {"name": _STR_100}),
        event=SliceElement("ThingCreated", {"class_id": _STR_PLAIN, "name": _STR_100}),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "usable Python name" in str(exc_info.value)


@pytest.mark.parametrize(
    ("aggregate_name", "slug"),
    [("Repo", "repo"), ("CurrentDomain", "current_domain")],
)
def test_slug_colliding_with_a_handler_local_raises(aggregate_name, slug):
    """The generated command handler reads ``repo`` and ``current_domain`` by name.

    ``repo`` holds the handler's repository. A slug that takes either name makes the
    handler call the wrong object: ``Repo`` gives ``repo.add(repo)``, and
    ``CurrentDomain`` gives ``current_domain.repository_for`` on the aggregate.
    """
    fragment = SliceFragment(
        aggregate=SliceElement(aggregate_name, {"name": _STR_100}),
        command=SliceElement(f"Create{aggregate_name}", {"name": _STR_100}),
        event=SliceElement(
            f"{aggregate_name}Created",
            {f"{slug}_id": _STR_PLAIN, "name": _STR_100},
        ),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert repr(slug) in str(exc_info.value)


@pytest.mark.parametrize("clashing_name", ["OrderSummary", "OrderProjector"])
def test_clash_with_a_derived_read_side_name_raises(clashing_name):
    """A fragment with no read side still defines ``<Aggregate>Summary`` and ``<Aggregate>Projector``.

    The generator derives both. An event named ``OrderSummary`` would have
    ``projectors.py`` import that name from both ``events`` and ``projection``.
    """
    fragment = SliceFragment(
        aggregate=SliceElement("Order", {"name": _STR_100}),
        command=SliceElement(clashing_name, {"name": _STR_100}),
        event=SliceElement("OrderCreated", {"order_id": _STR_PLAIN, "name": _STR_100}),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert clashing_name in str(exc_info.value)


@pytest.mark.parametrize(
    "clashing_name",
    [
        "Aggregate",
        "Self",
        "auto",
        "field",
        "OrderId",
        "on",
        "Event",
        "Projector",
        "current_domain",
    ],
)
def test_element_name_clashing_with_a_generated_import_raises(clashing_name):
    """When a module imports a symbol and defines a class of that name, the class rebinds the name.

    ``aggregate_base.py`` imports the event alongside ``Aggregate``, ``Self``,
    ``auto``, the shared type ``OrderId`` and, for a bounded string, ``field``. ``events.py`` imports ``Event``, and
    ``projectors.py`` imports the event alongside ``Projector`` and ``on``. An event
    named ``Aggregate`` makes ``class OrderBase(Aggregate)`` inherit the event in
    place of the aggregate base, and the create path then lacks ``raise_``.
    """
    fragment = _fragment_with(
        event=SliceElement(clashing_name, {"order_id": _STR_PLAIN, "name": _STR_100}),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert clashing_name in str(exc_info.value)


def test_command_named_current_domain_raises():
    """``command_handlers.py`` imports ``current_domain`` and the command by name.

    ``current_domain`` comes from ``protean`` and the command from ``.commands``.

    A command named ``current_domain`` would replace the domain proxy, and the
    handler would call ``repository_for`` on the command class.
    """
    fragment = _fragment_with(
        command=SliceElement("current_domain", {"name": _STR_100}),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "'current_domain'" in str(exc_info.value)
    assert "command_handlers.py" in str(exc_info.value)


@pytest.mark.parametrize(
    "role, clashing_name",
    [
        ("command", "Command"),
        ("projection", "Projection"),
        ("aggregate", "CommandHandler"),
        ("aggregate", "Projector"),
    ],
)
def test_element_named_for_its_own_base_class_raises(role, clashing_name):
    """Each generated module imports the base class its classes inherit from.

    ``class Command(Command, ...)`` reads the imported base and then rebinds the
    name, so a second class in the module would inherit the command. An aggregate
    named ``CommandHandler`` is imported into ``command_handlers.py``, which also
    imports the ``CommandHandler`` base.
    """
    if role == "projection":
        fragment = _fragment_with(
            projection=SliceElement(
                clashing_name,
                {
                    "order_id": IRField(
                        kind="standard", type="String", identifier=True
                    ),
                    "name": _STR_100,
                },
            ),
            projector=SliceProjector(
                name="OrderViewProjector", for_=clashing_name, consumes="OrderCreated"
            ),
        )
    elif role == "aggregate":
        fragment = SliceFragment(
            aggregate=SliceElement(clashing_name, {"name": _STR_100}),
            command=SliceElement("CreateOrder", {"name": _STR_100}),
            event=SliceElement(
                "OrderCreated", {"order_id": _STR_PLAIN, "name": _STR_100}
            ),
            slug="order",
        )
    else:
        fragment = _fragment_with(
            command=SliceElement(clashing_name, {"name": _STR_100}),
        )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert clashing_name in str(exc_info.value)


def test_generate_slice_plan_takes_no_domain_variable():
    """The generated code names no domain, so the generator takes no domain variable."""
    import inspect

    assert list(inspect.signature(generate_slice_plan).parameters) == [
        "fragment",
        "package",
        "project_root",
    ]


def test_a_third_positional_argument_raises(tmp_path):
    """A call that still passes the domain variable third fails.

    The value would otherwise arrive as the project root.
    """
    with pytest.raises(TypeError):
        generate_slice_plan(_valid_fragment(), "myproj", "myproj")


def test_event_named_for_a_builtin_the_generated_base_reads_raises():
    """``aggregate_base.py`` reads the builtin ``classmethod`` by name.

    The module decorates its create factory with ``@classmethod``. The module also
    imports the event. An event named ``classmethod`` renders
    ``from .events import classmethod`` above the class, so ``@classmethod`` calls the
    event class. Importing the generated base then raises before it defines the
    aggregate.
    """
    fragment = _fragment_with(
        event=SliceElement("classmethod", {"order_id": _STR_PLAIN, "name": _STR_100}),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "classmethod" in str(exc_info.value)
    assert "aggregate_base.py" in str(exc_info.value)


def test_command_named_for_a_builtin_only_the_base_reads_is_allowed():
    """The generator tracks builtins per module, as it tracks imports.

    ``commands.py`` never reads ``classmethod``, so a command of that name renders and
    runs.
    """
    fragment = _fragment_with(command=SliceElement("classmethod", {"name": _STR_100}))

    plan = _plan(fragment)

    assert 'class classmethod(Command, part_of="Order"):' in _content_for(
        plan, "commands.py"
    )
    assert "@classmethod" in _content_for(plan, "aggregate_base.py")
    for op in plan.operations:
        assert isinstance(op, CreateFileOperation)
        compile(op.content, op.path, "exec")


def test_name_clashing_with_another_module_only_is_allowed():
    """A class name collides with an import only when one module holds both.

    ``aggregate_base.py`` imports ``Aggregate`` and does not import the command, so a
    command of that name renders.
    """
    fragment = _fragment_with(command=SliceElement("Aggregate", {"name": _STR_100}))

    plan = _plan(fragment)

    assert 'class Aggregate(Command, part_of="Order"):' in _content_for(
        plan, "commands.py"
    )
    assert "from .commands import Aggregate" in _content_for(
        plan, "command_handlers.py"
    )
    assert "class OrderBase(Aggregate, abstract=True):" in _content_for(
        plan, "aggregate_base.py"
    )
    for op in plan.operations:
        assert isinstance(op, CreateFileOperation)
        compile(op.content, op.path, "exec")


def test_field_type_imports_are_per_module():
    """The event is the one write-side element that may carry fewer fields than the aggregate."""
    fields = {
        "name": _STR_100,
        "due_on": IRField(kind="standard", type="Date", required=True),
    }
    fragment = SliceFragment(
        aggregate=SliceElement("Order", dict(fields)),
        command=SliceElement("CreateOrder", dict(fields)),
        event=SliceElement("OrderCreated", {"order_id": _STR_PLAIN, "name": _STR_100}),
    )

    plan = _plan(fragment)

    assert "from datetime import date" in _content_for(plan, "aggregate_base.py")
    assert "from datetime import date" in _content_for(plan, "commands.py")
    assert "from datetime import date" not in _content_for(plan, "events.py")


def test_projection_named_for_the_projector_local_raises():
    """The projector stores the projection in ``summary``, then asks for its repository.

    A projection named ``summary`` would make the second call pass the instance in
    place of the class.
    """
    fragment = _fragment_with(
        projection=SliceElement(
            "summary",
            {
                "order_id": IRField(kind="standard", type="String", identifier=True),
                "name": _STR_100,
            },
        ),
        projector=SliceProjector(
            name="OrderProjector", for_="summary", consumes="OrderCreated"
        ),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "summary" in str(exc_info.value)


def _explicit_read_side(projection_fields) -> SliceFragment:
    return _fragment_with(
        projection=SliceElement("OrderView", projection_fields),
        projector=SliceProjector(
            name="OrderViewProjector", for_="OrderView", consumes="OrderCreated"
        ),
    )


_PROJECTION_KEY = IRField(kind="standard", type="String", identifier=True)


def test_projection_field_the_event_does_not_carry_raises():
    """The projector reads every projection field off the event (ADR-0041).

    When the event lacks a projection field, the projector raises as it handles the event.
    """
    fragment = _explicit_read_side({"order_id": _PROJECTION_KEY, "extra": _STR_100})

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "extra" in str(exc_info.value)


def test_projection_field_shaped_differently_from_the_event_raises():
    """A projection's non-key fields carry the event field's type and constraints (ADR-0041).

    The projector copies the value across unchanged.
    """
    fragment = _explicit_read_side(
        {
            "order_id": _PROJECTION_KEY,
            "name": IRField(kind="standard", type="Integer", required=True),
        }
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "name" in str(exc_info.value)


def test_aggregate_named_as_its_own_slug_raises():
    """An aggregate name already in snake case equals its slug.

    The handler then renders ``order_item = order_item.create(...)``. Python makes the
    name local for the whole method, so reading the imported class raises
    ``UnboundLocalError``.
    """
    fragment = SliceFragment(
        aggregate=SliceElement("order_item", {"name": _STR_100}),
        command=SliceElement("CreateOrderItem", {"name": _STR_100}),
        event=SliceElement(
            "OrderItemCreated", {"order_item_id": _STR_PLAIN, "name": _STR_100}
        ),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "OrderItem" in str(exc_info.value)


@pytest.mark.parametrize("projection_name", ["summary", "repo", "event", "self"])
def test_projection_named_for_a_projector_local_raises(projection_name):
    """The projector method reads the projection class by name.

    The method also binds ``self``, ``event``, ``summary`` and ``repo``, so a projection
    named for any of them resolves to the local.
    """
    fragment = _fragment_with(
        projection=SliceElement(
            projection_name,
            {
                "order_id": IRField(kind="standard", type="String", identifier=True),
                "name": _STR_100,
            },
        ),
        projector=SliceProjector(
            name="OrderProjector", for_=projection_name, consumes="OrderCreated"
        ),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert projection_name in str(exc_info.value)


@pytest.mark.parametrize("aggregate_name", ["self", "command", "repo"])
def test_aggregate_named_for_a_handler_local_raises(aggregate_name):
    """The handler method reads the aggregate class by name, for ``create`` and its repository.

    The method also binds ``self``, ``command`` and ``repo``. An aggregate named
    ``command`` renders ``order = command.create(...)``. That call goes to the command
    instance, so the slice cannot create the aggregate.
    """
    fragment = SliceFragment(
        aggregate=SliceElement(aggregate_name, {"name": _STR_100}),
        command=SliceElement("CreateOrder", {"name": _STR_100}),
        event=SliceElement("OrderCreated", {"order_id": _STR_PLAIN, "name": _STR_100}),
        # With a supplied slug, the generator derives none from the name, so only
        # the handler-local collision applies.
        slug="order",
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert aggregate_name in str(exc_info.value)


def test_event_field_reserved_on_the_derived_projection_raises():
    """A fragment with no read side derives its projection from the event.

    The event's field names then have to avoid the projection's reserved names too.
    ``state_`` is free on an event and a member of ``Projection``.
    """
    fragment = _fragment_with(
        event=SliceElement(
            "OrderCreated", {"order_id": _STR_PLAIN, "state_": _STR_100}
        ),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "state_" in str(exc_info.value)


@pytest.mark.parametrize("event_name", ["cls", "name"])
def test_event_named_for_a_create_factory_local_raises(event_name):
    """The create factory reads the event class by name to raise it.

    The factory also binds ``cls``, the slug and one parameter per aggregate field, so
    an event named ``cls`` or after an aggregate field resolves to the local.
    """
    fragment = _fragment_with(
        event=SliceElement(event_name, {"order_id": _STR_PLAIN, "name": _STR_100}),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert event_name in str(exc_info.value)


@pytest.mark.parametrize(
    ("clashing_name", "field_type"),
    [("str", "String"), ("int", "Integer"), ("float", "Float"), ("bool", "Boolean")],
)
def test_element_named_for_a_field_annotation_raises(clashing_name, field_type):
    """The field declarations resolve their plain annotations at module level.

    An event named ``str`` is imported into ``aggregate_base.py``, where the create
    factory's ``name: str`` parameter then resolves to the event class.
    """
    typed = IRField(kind="standard", type=field_type, required=True)
    fragment = _fragment_with(
        aggregate=SliceElement("Order", {"value": typed}),
        event=SliceElement(clashing_name, {"order_id": _STR_PLAIN, "value": typed}),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert clashing_name in str(exc_info.value)


_QTY = IRField(kind="standard", type="Integer", required=True)


@pytest.mark.parametrize(
    ("command_name", "modules"),
    [("OrderId", ["command_handlers.py"]), ("int", ["commands.py"])],
)
def test_command_named_for_an_annotation_raises(command_name, modules):
    """A command cannot take a name that a module holding it reads as an annotation.

    ``command_handlers.py`` imports the command, and its handler returns
    ``OrderId``. ``commands.py`` defines the command and annotates a field with
    ``int``.
    """
    fragment = SliceFragment(
        aggregate=SliceElement("Order", {"qty": _QTY}),
        command=SliceElement(command_name, {"qty": _QTY}),
        event=SliceElement("OrderCreated", {"order_id": _STR_PLAIN, "qty": _QTY}),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    message = str(exc_info.value)
    assert repr(command_name) in message
    assert [module for module in modules if module not in message] == []


def test_identity_key_leaves_str_free_in_its_own_module():
    """The identity key is annotated with the shared identity type.

    ``projection.py`` here declares the key and an ``int`` and never reads ``str``,
    so a projection named ``str`` renders.
    """
    fragment = SliceFragment(
        aggregate=SliceElement("Order", {"qty": _QTY}),
        command=SliceElement("CreateOrder", {"qty": _QTY}),
        event=SliceElement("OrderCreated", {"order_id": _STR_PLAIN, "qty": _QTY}),
        projection=SliceElement(
            "str",
            {
                "order_id": IRField(kind="standard", type="String", identifier=True),
                "qty": _QTY,
            },
        ),
        projector=SliceProjector(
            name="OrderViewProjector", for_="str", consumes="OrderCreated"
        ),
    )

    plan = _plan(fragment)

    assert "class str(Projection):" in _content_for(plan, "projection.py")
    assert "projector_for=str" in _content_for(plan, "projectors.py")
    for op in plan.operations:
        assert isinstance(op, CreateFileOperation)
        compile(op.content, op.path, "exec")


@pytest.mark.parametrize("field_name", ["id", "order_id"])
@pytest.mark.parametrize(
    "ir_field",
    [
        _STR_PLAIN,
        _STR_100,
        IRField(kind="standard", type="Integer", required=True),
        IRField(kind="standard", type="Date", required=True),
    ],
    ids=["string", "bounded-string", "integer", "date"],
)
def test_aggregate_declaring_its_own_identifier_raises(field_name, ir_field):
    """The generator writes the aggregate's identifier, so the model declares none.

    The refusal is the same for every type, and names the line the generator writes.
    """
    fields = {field_name: ir_field, "name": _STR_100}
    fragment = _fragment_with(
        aggregate=SliceElement("Order", dict(fields)),
        command=SliceElement("CreateOrder", dict(fields)),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert str(exc_info.value) == (
        f"The aggregate 'Order' declares {field_name!r}. The generator writes the "
        "aggregate's identifier as order_id: OrderId = auto(identifier=True). Drop "
        f"{field_name!r} from the model."
    )


@pytest.mark.parametrize("role", ["aggregate", "command", "event"])
def test_identity_key_marked_outside_a_projection_raises(role):
    """The ``key`` flag is valid only on a projection's identifier field (ADR-0041).

    If an event marks its identifier reference ``user_id`` as a key, the derived
    projection gets a second identity key.
    """
    marked = IRField(kind="standard", type="String", required=True, identifier=True)
    element = {
        "aggregate": SliceElement("Order", {"name": _STR_100, "user_id": marked}),
        "command": SliceElement("CreateOrder", {"name": _STR_100, "user_id": marked}),
        "event": SliceElement(
            "OrderCreated", {"order_id": _STR_PLAIN, "user_id": marked}
        ),
    }[role]

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(_fragment_with(**{role: element}))

    assert "user_id" in str(exc_info.value)


@pytest.mark.parametrize("role", ["aggregate", "command", "event"])
def test_optional_authored_field_raises(role):
    """Under the event model grammar (ADR-0041), every authored field is required.

    The generator renders every field with no default, which makes it required. The slice would silently make an optional field required.
    """
    optional = IRField(kind="standard", type="String", required=False, max_length=50)
    element = {
        "aggregate": SliceElement("Order", {"name": _STR_100, "note": optional}),
        "command": SliceElement("CreateOrder", {"name": _STR_100, "note": optional}),
        "event": SliceElement(
            "OrderCreated", {"order_id": _STR_PLAIN, "note": optional}
        ),
    }[role]

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(_fragment_with(**{role: element}))

    assert "note" in str(exc_info.value)


def test_projection_key_marked_required_raises():
    """Under the event model grammar (ADR-0041), the projection's identity key has no required flag.

    The framework requires the key because it is the identifier, and the generated
    declaration states no ``required`` option.
    """
    fragment = _explicit_read_side(
        {
            "order_id": IRField(
                kind="standard", type="String", required=True, identifier=True
            ),
            "name": _STR_100,
        }
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "order_id" in str(exc_info.value)


def test_unbounded_field_named_for_an_imported_field_factory_is_accepted():
    """A bare annotation does not bind its field name in the class body.

    ``field`` is an imported factory. An unbounded field of that name next to a
    bounded one declares and constructs without error.
    """
    fragment = _aligned_fragment(
        {
            "field": _STR_PLAIN,
            "note": IRField(
                kind="standard", type="String", required=True, max_length=50
            ),
        }
    )

    plan = _plan(fragment)

    events = _content_for(plan, "events.py")
    assert "field: str\n" in events
    assert "note: str = field(max_length=50)" in events


def test_element_clashing_with_the_generated_handler_name_raises():
    """The generated command handler is one of the slice's class names."""
    fragment = _fragment_with(
        command=SliceElement("OrderCommandHandler", {"name": _STR_100})
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "OrderCommandHandler" in str(exc_info.value)


@pytest.mark.parametrize(
    "ir_field",
    [
        IRField(kind="identifier", type="String", required=True),
        IRField(kind="text", type="String", required=True),
        IRField(kind="text", type="Integer", required=True),
    ],
)
def test_mismatched_kind_and_type_raises(ir_field):
    """Under the event model grammar (ADR-0041), each type pairs with one kind.

    Every supported type pairs with ``standard``, so the generator refuses any other
    kind.
    """
    fragment = _fragment_with(aggregate=SliceElement("Order", {"ref": ir_field}))

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert f"pairs kind {ir_field.kind!r} with type {ir_field.type!r}" in str(
        exc_info.value
    )


@pytest.mark.parametrize(
    ("kind", "type_name"), [("text", "Text"), ("identifier", "Identifier")]
)
def test_removed_types_from_a_mapping_are_unsupported(kind, type_name):
    """``Text`` and ``Identifier`` left the field vocabulary, so the generator refuses them."""
    mapping = parse_model(_PARSED_MODEL)
    mapping["aggregate"]["fields"]["note"] = {
        "kind": kind,
        "type": type_name,
        "required": True,
    }
    fragment = SliceFragment.from_mapping(mapping)

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert f"has unsupported type {type_name!r}" in str(exc_info.value)


@pytest.mark.parametrize("field_type", ["Integer", "Date", "Boolean"])
def test_max_length_on_a_type_that_takes_no_bound_raises(field_type):
    """``max_length`` applies only to strings, and the renderers drop it on other types.

    The slice would then silently drop part of the fragment.
    """
    fragment = _fragment_with(
        aggregate=SliceElement(
            "Order",
            {
                "ref": IRField(
                    kind="standard", type=field_type, required=True, max_length=10
                )
            },
        ),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "max_length" in str(exc_info.value)


def test_projector_handler_is_named_after_the_event():
    """The grammar allows any event name, so the handler is named for the event it consumes.

    An ``OrderPlaced`` event used to generate ``on_order_created``, documented as
    handling creation.
    """
    fragment = _fragment_with(
        event=SliceElement("OrderPlaced", {"order_id": _STR_PLAIN, "name": _STR_100}),
    )

    projectors = _content_for(_plan(fragment), "projectors.py")

    assert "def on_order_placed(self, event: OrderPlaced)" in projectors
    assert "on_order_created" not in projectors
    assert "is created" not in projectors


def test_projector_handler_name_is_unchanged_for_the_default_event():
    projectors = _content_for(_plan(_fragment_with()), "projectors.py")

    assert "def on_order_created(self, event: OrderCreated)" in projectors
    assert "Create a OrderSummary when a Order is created." in projectors


def test_default_event_handler_is_named_for_the_slug_not_the_event():
    """The aggregate name and the event name can give different slugs.

    ``aB`` normalizes to class ``AB`` and slug ``a_b``, while ``ABCreated`` is one word
    plus ``Created`` and gives ``ab_created``. The default event keeps the handler name
    ``add`` has always written, built from the aggregate's slug.
    """
    fragment = SliceFragment(
        aggregate=SliceElement("AB", {"name": _STR_100}),
        command=SliceElement("CreateAB", {"name": _STR_100}),
        event=SliceElement("ABCreated", {"a_b_id": _STR_PLAIN, "name": _STR_100}),
        slug="a_b",
    )

    projectors = _content_for(_plan(fragment), "projectors.py")

    assert "def on_a_b_created(self, event: ABCreated)" in projectors


def test_command_handler_method_is_named_after_the_command():
    """The handler method follows the framework's ``handle_<command_slug>`` convention.

    The grammar allows any command name. A ``PlaceOrder`` command used to generate
    ``handle_create_order``.
    """
    fragment = _fragment_with(command=SliceElement("PlaceOrder", {"name": _STR_100}))

    handlers = _content_for(_plan(fragment), "command_handlers.py")

    assert "def handle_place_order(self, command: PlaceOrder) -> OrderId:" in handlers
    assert "handle_create_order" not in handlers
    assert "Create a Order from PlaceOrder and persist it." in handlers


def test_command_handler_method_is_unchanged_for_the_default_command():
    handlers = _content_for(
        _plan(_fragment_with()),
        "command_handlers.py",
    )

    assert "def handle_create_order(self, command: CreateOrder) -> OrderId:" in handlers
    assert "Create a Order from the command and persist it." in handlers


def test_default_command_handler_method_is_named_for_the_slug_not_the_command():
    """The aggregate name and the command name can give different slugs.

    ``aB`` normalizes to class ``AB`` and slug ``a_b``, while ``CreateAB`` gives
    ``create_ab``. The default command keeps the handler name ``add`` has always
    written, built from the aggregate's slug.
    """
    fragment = SliceFragment(
        aggregate=SliceElement("AB", {"name": _STR_100}),
        command=SliceElement("CreateAB", {"name": _STR_100}),
        event=SliceElement("ABCreated", {"a_b_id": _STR_PLAIN, "name": _STR_100}),
        slug="a_b",
    )

    handlers = _content_for(_plan(fragment), "command_handlers.py")

    assert "def handle_create_a_b(self, command: CreateAB) -> ABId:" in handlers


def test_command_docstring_is_accurate_for_a_non_creation_command():
    fragment = _fragment_with(command=SliceElement("PlaceOrder", {"name": _STR_100}))

    commands = _content_for(_plan(fragment), "commands.py")

    assert '"""Command for the Order aggregate."""' in commands
    assert "create a new" not in commands


def test_command_docstring_is_unchanged_for_the_default_command():
    commands = _content_for(_plan(_fragment_with()), "commands.py")

    assert '"""Command to create a new Order."""' in commands


def test_explicitly_empty_slug_raises():
    """``None`` is the absence value for the slug override, so an empty string is a bad slug.

    The generator writes the slug into the slice's paths, into a local variable in the
    handler and into the event's id field. The generator rejects an empty one, so it
    never plans a slice for a different slug.
    """
    fragment = SliceFragment(
        aggregate=SliceElement("Order", {"name": _STR_100}),
        command=SliceElement("CreateOrder", {"name": _STR_100}),
        event=SliceElement("OrderCreated", {"order_id": _STR_PLAIN, "name": _STR_100}),
        slug="",
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "usable Python name" in str(exc_info.value)


@pytest.mark.parametrize("bad_name", ["__class__", "__init__", "__evt"])
def test_element_name_with_two_underscores_raises(bad_name):
    """The generated code reads these names inside a class body.

    Python mangles a ``__name`` reference to ``_Class__name``, so the read misses. The
    compiler binds ``__class__`` in any method that mentions it. An event of that name
    then makes the create factory raise the enclosing aggregate class.
    """
    fragment = _fragment_with(
        event=SliceElement(bad_name, {"order_id": _STR_PLAIN, "name": _STR_100}),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert bad_name in str(exc_info.value)


@pytest.mark.parametrize(
    ("fragment", "filename", "statement"),
    [
        (
            SliceFragment(
                aggregate=SliceElement("_Order", {"name": _STR_100}),
                command=SliceElement("CreateOrder", {"name": _STR_100}),
                event=SliceElement(
                    "OrderCreated", {"order_id": _STR_PLAIN, "name": _STR_100}
                ),
                slug="order",
            ),
            "aggregate.py",
            "class _Order(_OrderBase):",
        ),
        (
            _fragment_with(command=SliceElement("_PlaceOrder", {"name": _STR_100})),
            "commands.py",
            'class _PlaceOrder(Command, part_of="Order"):',
        ),
    ],
    ids=["aggregate", "command"],
)
def test_single_underscore_names_are_accepted(fragment, filename, statement):
    """One leading underscore marks an ordinary private name, which Python does not mangle."""
    plan = _plan(fragment)

    assert statement in _content_for(plan, filename)
    for op in plan.operations:
        assert isinstance(op, CreateFileOperation)
        compile(op.content, op.path, "exec")


def test_event_named_for_an_overridden_slug_raises():
    """The collision check for the aggregate base uses the slug the renderer receives.

    With a ``slug`` override, that slug differs from the one the aggregate name
    derives. The factory stores the new aggregate in a local named for the slug. An
    event named for the override would then resolve to that aggregate instance.
    """
    fragment = SliceFragment(
        aggregate=SliceElement("Order", {"name": _STR_100}),
        command=SliceElement("CreateOrder", {"name": _STR_100}),
        event=SliceElement("custom", {"custom_id": _STR_PLAIN, "name": _STR_100}),
        slug="custom",
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "custom" in str(exc_info.value)


@pytest.mark.parametrize(
    "bad_package", ["../outside", "my proj", "my.proj", "class", "", "src/myproj"]
)
def test_package_that_is_not_a_usable_name_raises(bad_package):
    """``generate_slice_plan`` is exported and takes the package directly.

    The CLI, the MCP tool or a direct caller may pass an unresolved package. The
    package names the directory the generator plans the slice under. ``../outside``
    would plan files outside the package. ``my.proj`` would write
    ``src/my.proj/order/``, a folder Python cannot import as a package.
    """
    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(_fragment_with(), bad_package)

    assert "package" in str(exc_info.value)


@pytest.mark.parametrize(
    ("package", "slug", "aggregate_name"),
    [
        (["myproj"], None, "Order"),
        (7, None, "Order"),
        ("myproj", 7, "Order"),
        ("myproj", None, 7),
    ],
)
def test_input_that_is_not_a_string_raises(package, slug, aggregate_name):
    """The CLI, the MCP tool and direct callers reach ``generate_slice_plan`` with no hint checks.

    The CLI and the MCP tool can pass it any value. A caller can also build a
    ``SliceFragment`` without ``from_mapping``. The generator writes each name into
    the generated code unchanged. Without the generator's own check,
    ``str.isidentifier`` would raise ``AttributeError``, or the split that derives
    the slug would raise ``TypeError``.
    """
    fragment = _fragment_with(
        aggregate=SliceElement(aggregate_name, {"name": _STR_100}), slug=slug
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment, package)

    assert "is not a string" in str(exc_info.value)


def test_command_field_shaped_differently_from_the_aggregate_raises():
    """The handler passes each command field to ``create()``, whose parameters take the aggregate's types.

    A command that carries ``name`` as an Integer renders
    ``Order.create(name=command.name)`` against a ``name: str`` parameter.
    ``create()`` then rejects a command the author considers valid.
    """
    fragment = _fragment_with(
        command=SliceElement(
            "CreateOrder",
            {"name": IRField(kind="standard", type="Integer", required=True)},
        ),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "'name'" in str(exc_info.value)


def test_command_field_bounded_differently_from_the_aggregate_raises():
    """The generator compares the command's constraints with the aggregate's, as it compares types.

    A command bounded at 200 accepts a name that the aggregate's bound of 100 rejects.
    The slice would take the command and fail on the create.
    """
    fragment = _fragment_with(
        command=SliceElement(
            "CreateOrder",
            {
                "name": IRField(
                    kind="standard", type="String", required=True, max_length=200
                )
            },
        ),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "'name'" in str(exc_info.value)


def test_event_field_shaped_differently_from_the_aggregate_raises():
    """The create factory raises the event with each field read off the aggregate.

    The factory passes the aggregate's string to an Integer ``name`` on the event.
    The event then fails as soon as the aggregate is created.
    """
    fragment = _fragment_with(
        event=SliceElement(
            "OrderCreated",
            {
                "order_id": _STR_PLAIN,
                "name": IRField(kind="standard", type="Integer", required=True),
            },
        ),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "'name'" in str(exc_info.value)


@pytest.mark.parametrize("bound", [0, -1, 1.5, True, "20"])
def test_max_length_that_is_not_a_positive_integer_raises(bound):
    """Under the event model grammar (ADR-0041), ``max_length`` is a positive integer.

    ``IRField`` does not enforce its hints. A zero or negative bound renders a
    declaration a required field can never satisfy. A float, a bool or a string
    renders an invalid bound. Before this check, such a value raised a ``TypeError``
    from the comparison in place of the generator's own error.
    """
    fragment = _fragment_with(
        aggregate=SliceElement(
            "Order",
            {
                "name": IRField(
                    kind="standard", type="String", required=True, max_length=bound
                )
            },
        ),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "max_length" in str(exc_info.value)


@pytest.mark.parametrize(
    ("flag_name", "value"),
    [
        ("required", "false"),
        ("required", 1),
        ("required", None),
        ("identifier", "yes"),
        ("identifier", 1),
    ],
)
def test_field_flag_that_is_not_a_boolean_raises(flag_name, value):
    """``required`` and ``identifier`` are boolean flags.

    ``IRField`` does not enforce its hints. The guards that read the flags test
    truthiness. ``required="false"`` would silently give a required field. A truthy
    ``identifier`` would silently make the field the projection's key. Only a real
    boolean passes.
    """
    field = IRField(
        kind="standard", type="String", **{"required": True, flag_name: value}
    )
    fragment = _fragment_with(aggregate=SliceElement("Order", {"name": field}))

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert flag_name in str(exc_info.value)


def test_event_docstring_is_accurate_for_a_non_creation_event():
    fragment = _fragment_with(
        event=SliceElement("OrderPlaced", {"order_id": _STR_PLAIN, "name": _STR_100}),
    )

    events = _content_for(_plan(fragment), "events.py")

    assert '"""Event emitted by the Order aggregate."""' in events
    assert "is created" not in events


def test_event_docstring_is_unchanged_for_the_default_event():
    events = _content_for(_plan(_fragment_with()), "events.py")

    assert '"""Event emitted when a Order is created."""' in events


def test_required_strings_keep_the_plain_annotation_form():
    """A required string renders as a bare annotation or as ``str = field(max_length=N)``.

    Both forms build a required string field with the ``min_length=1`` floor, so
    each refuses ``""``.
    """
    fragment = _aligned_fragment(
        {
            "name": _STR_100,
            "code": _STR_PLAIN,
        }
    )

    base = _content_for(_plan(fragment), "aggregate_base.py")

    assert "code: str\n" in base
    assert "name: str = field(max_length=100)" in base


def test_fragment_slug_overrides_the_name_derived_one():
    """A name's class and its slug can disagree.

    A caller that normalized the name therefore passes its slug.

    ``aB`` normalizes to class ``AB`` and slug ``a_b``, while ``_slug_for('AB')`` is
    ``ab``. Without the override, the generator would look for the wrong id field and
    reject a slice ``add`` used to plan.
    """
    fragment = SliceFragment(
        aggregate=SliceElement("AB", {"name": _STR_100}),
        command=SliceElement("CreateAB", {"name": _STR_100}),
        event=SliceElement("ABCreated", {"a_b_id": _STR_PLAIN, "name": _STR_100}),
        slug="a_b",
    )

    plan = _plan(fragment)

    assert plan.operations[0].path == "src/myproj/a_b/__init__.py"
    assert "a_b_id=a_b.a_b_id" in _content_for(plan, "aggregate_base.py")


def test_half_present_read_side_raises(tmp_path):
    fragment = SliceFragment(
        aggregate=SliceElement("Order", {"name": _STR_100}),
        command=SliceElement("CreateOrder", {"name": _STR_100}),
        event=SliceElement("OrderCreated", {"order_id": _STR_PLAIN, "name": _STR_100}),
        projection=SliceElement(
            "OrderSummary",
            {"order_id": IRField(kind="standard", type="String", identifier=True)},
        ),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "read side" in str(exc_info.value)


def test_projector_without_projection_raises(tmp_path):
    fragment = SliceFragment(
        aggregate=SliceElement("Order", {"name": _STR_100}),
        command=SliceElement("CreateOrder", {"name": _STR_100}),
        event=SliceElement("OrderCreated", {"order_id": _STR_PLAIN, "name": _STR_100}),
        projector=SliceProjector(
            name="OrderProjector", for_="OrderSummary", consumes="OrderCreated"
        ),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "read side" in str(exc_info.value)


def test_projector_wired_to_the_wrong_participant_raises(tmp_path):
    """A mismatched projector would reference a class the slice does not define."""
    fragment = SliceFragment(
        aggregate=SliceElement("Order", {"name": _STR_100}),
        command=SliceElement("CreateOrder", {"name": _STR_100}),
        event=SliceElement("OrderCreated", {"order_id": _STR_PLAIN, "name": _STR_100}),
        projection=SliceElement(
            "OrderSummary",
            {"order_id": IRField(kind="standard", type="String", identifier=True)},
        ),
        projector=SliceProjector(
            name="OrderProjector", for_="WrongName", consumes="OrderCreated"
        ),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "WrongName" in str(exc_info.value)


def test_projector_consuming_the_wrong_event_raises(tmp_path):
    fragment = SliceFragment(
        aggregate=SliceElement("Order", {"name": _STR_100}),
        command=SliceElement("CreateOrder", {"name": _STR_100}),
        event=SliceElement("OrderCreated", {"order_id": _STR_PLAIN, "name": _STR_100}),
        projection=SliceElement(
            "OrderSummary",
            {"order_id": IRField(kind="standard", type="String", identifier=True)},
        ),
        projector=SliceProjector(
            name="OrderProjector", for_="OrderSummary", consumes="OrderUpdated"
        ),
    )

    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(fragment)

    assert "OrderUpdated" in str(exc_info.value)


_PARSED_MODEL = """aggregate Order:
    field name: string(max_length=100)

command CreateOrder:
    field name: string(max_length=100)

event OrderCreated:
    field order_id: string
    field name: string(max_length=100)

projection OrderSummary:
    field order_id: string(key)
    field name: string(max_length=100)

projector OrderProjector:
    for OrderSummary
    consumes OrderCreated
"""


def _parsed_with_key(key: str) -> SliceFragment:
    model = _PARSED_MODEL.replace(
        "field order_id: string(key)", f"field order_id: {key}"
    )
    return SliceFragment.from_mapping(parse_model(model))


def test_parsed_key_bounded_below_the_id_raises():
    with pytest.raises(SliceGeneratorError) as exc_info:
        _plan(_parsed_with_key("string(key, max_length=20)"))

    message = str(exc_info.value)
    assert "cannot hold the aggregate's id" in message
    assert "string(key)" in message


def test_parsed_key_bounded_at_the_id_length_renders_the_bound():
    plan = _plan(_parsed_with_key("string(key, max_length=36)"))

    assert "order_id: OrderId = field(identifier=True, max_length=36)" in _content_for(
        plan, "projection.py"
    )


def test_parsed_model_promotes_to_a_plan():
    """``SliceFragment.from_mapping`` turns the parser's plain data into the generator's dataclasses.

    It is the one step between the parser and the generator. The grammar's projector
    key is ``for``, a Python keyword, so the fragment stores it in ``for_``.
    """
    fragment = SliceFragment.from_mapping(parse_model(_PARSED_MODEL))

    assert fragment.projector is not None
    assert fragment.projector.for_ == "OrderSummary"
    assert fragment.projector.consumes == "OrderCreated"

    plan = _plan(fragment)

    assert [op.path for op in plan.operations] == [
        f"src/myproj/order/{filename}"
        for filename in (
            "__init__.py",
            "identity.py",
            "aggregate_base.py",
            "aggregate.py",
            "commands.py",
            "events.py",
            "command_handlers.py",
            "projection.py",
            "projectors.py",
        )
    ]
    assert "name: str = field(max_length=100)" in _content_for(
        plan, "aggregate_base.py"
    )
    assert "class OrderProjector" in _content_for(plan, "projectors.py")
    assert "order_id: OrderId = field(identifier=True, max_length=36)" in _content_for(
        plan, "projection.py"
    )


def test_parsed_write_side_only_model_derives_its_read_side():
    model = _PARSED_MODEL.split("projection OrderSummary:")[0]

    fragment = SliceFragment.from_mapping(parse_model(model))

    assert fragment.projection is None
    assert fragment.projector is None
    assert "class OrderSummary" in _content_for(_plan(fragment), "projection.py")


def test_parser_and_generator_derive_the_same_slug():
    """The fragment carries the normalized class name and no slug.

    The parser and the generator have to derive the same slug from it. That slug has
    to match the one ``protean add`` derives from the name as authored. For
    ``orderItem``, which differs from its class name, all three derive
    ``order_item``. For a few names, such as ``aB``, they differ: the class is ``AB``
    and its slug is ``ab``, while ``add aB`` gives ``a_b``. The parser rejects those
    names, as ``TestParseRejections.test_aggregate_name_whose_slug_disagrees_with_add``
    shows.
    """
    model = (
        "aggregate orderItem:\n    field name: string\n\n"
        "command CreateOrderItem:\n    field name: string\n\n"
        "event OrderItemCreated:\n"
        "    field order_item_id: string\n"
        "    field name: string\n"
    )

    plan = _plan(SliceFragment.from_mapping(parse_model(model)))

    assert plan.operations[0].path == "src/myproj/order_item/__init__.py"
    assert "order_item_id=order_item.order_item_id" in _content_for(
        plan, "aggregate_base.py"
    )


@pytest.mark.parametrize(
    ("mapping", "expected"),
    [
        ("not a fragment", "mapping"),
        ({"aggregate": {"name": "Order", "fields": {}}}, "'command', 'event'"),
        (
            {
                "aggregate": {"name": "Order", "fields": {}},
                "command": {"name": "CreateOrder", "fields": {}},
                "event": {"name": "OrderCreated", "fields": {}},
                "entity": {"name": "Line", "fields": {}},
            },
            "'entity'",
        ),
        (
            {
                "aggregate": {"fields": {}},
                "command": {"name": "CreateOrder", "fields": {}},
                "event": {"name": "OrderCreated", "fields": {}},
            },
            "'name'",
        ),
        (
            {
                "aggregate": {"name": "Order", "fields": []},
                "command": {"name": "CreateOrder", "fields": {}},
                "event": {"name": "OrderCreated", "fields": {}},
            },
            "fields",
        ),
        (
            {
                "aggregate": {
                    "name": "Order",
                    "fields": {"name": {"kind": "standard", "min_length": 2}},
                },
                "command": {"name": "CreateOrder", "fields": {}},
                "event": {"name": "OrderCreated", "fields": {}},
            },
            "'name'",
        ),
        (
            {
                "aggregate": {"name": "Order", "fields": {}},
                "command": {"name": "CreateOrder", "fields": {}},
                "event": {"name": "OrderCreated", "fields": {}},
                "projection": {"name": "OrderSummary", "fields": {}},
                "projector": {"name": "OrderProjector", "for": "OrderSummary"},
            },
            "'consumes'",
        ),
        (
            {
                "aggregate": "Order",
                "command": {"name": "CreateOrder", "fields": {}},
                "event": {"name": "OrderCreated", "fields": {}},
            },
            "not an element",
        ),
        (
            {
                "aggregate": {
                    "name": "Order",
                    "fields": {},
                    "description": "the order",
                },
                "command": {"name": "CreateOrder", "fields": {}},
                "event": {"name": "OrderCreated", "fields": {}},
            },
            "'description'",
        ),
        (
            {
                "aggregate": {"name": "Order", "fields": {}},
                "command": {"name": "CreateOrder", "fields": {}},
                "event": {"name": "OrderCreated", "fields": {}},
                "projection": {"name": "OrderSummary", "fields": {}},
                "projector": {
                    "name": "OrderProjector",
                    "for": "OrderSummary",
                    "consumes": "OrderCreated",
                    "module": "projectors",
                },
            },
            "'module'",
        ),
        (
            {
                "aggregate": {"name": 7, "fields": {}},
                "command": {"name": "CreateOrder", "fields": {}},
                "event": {"name": "OrderCreated", "fields": {}},
            },
            "not a string",
        ),
        (
            {
                "aggregate": {"name": "Order", "fields": {"name": "string"}},
                "command": {"name": "CreateOrder", "fields": {}},
                "event": {"name": "OrderCreated", "fields": {}},
            },
            "not an IR field entry",
        ),
        (
            {
                "aggregate": {
                    "name": "Order",
                    "fields": {7: {"kind": "standard", "type": "String"}},
                },
                "command": {"name": "CreateOrder", "fields": {}},
                "event": {"name": "OrderCreated", "fields": {}},
            },
            "keyed by 7",
        ),
        (
            {
                "aggregate": {
                    "name": "Order",
                    "fields": {None: {"kind": "standard", "type": "String"}},
                },
                "command": {"name": "CreateOrder", "fields": {}},
                "event": {"name": "OrderCreated", "fields": {}},
            },
            "keyed by None",
        ),
        (
            {
                "aggregate": {"name": "Order", "fields": {}},
                "command": {"name": "CreateOrder", "fields": {}},
                "event": {"name": "OrderCreated", "fields": {}},
                "projection": {"name": "OrderSummary", "fields": {}},
                "projector": "OrderProjector",
            },
            "not a projector",
        ),
        (
            {
                "aggregate": {"name": "Order", "fields": {}},
                "command": {"name": "CreateOrder", "fields": {}},
                "event": {"name": "OrderCreated", "fields": {}},
                "projection": {"name": "OrderSummary", "fields": {}},
                "projector": {
                    "name": 7,
                    "for": "OrderSummary",
                    "consumes": "OrderCreated",
                },
            },
            "not a string",
        ),
    ],
)
def test_mapping_that_is_not_a_fragment_raises(mapping, expected):
    """The adapter reads the shape only, and rejects what it cannot read.

    The generator does not render ``min_length``, so the adapter rejects a field entry
    that carries it. The adapter also rejects a field key that is not a string.
    Coercing that key would name a field the fragment does not hold. The fragment a
    caller gets never says less than the mapping the caller passed.
    """
    with pytest.raises(SliceGeneratorError) as exc_info:
        SliceFragment.from_mapping(mapping)

    assert expected in str(exc_info.value)


def test_field_entry_keyed_by_something_that_is_not_a_string_raises():
    """If the adapter read entry keys through ``str``, a non-string key could replace another entry.

    The non-string key prints as a field name. It would replace the mapping's entry
    under that name. The fragment says that field is a ``String``, and the generator would
    render an ``Integer``.
    """

    class PrintsAsType:
        def __str__(self) -> str:
            return "type"

    mapping = {
        "aggregate": {
            "name": "Order",
            "fields": {
                "name": {
                    "kind": "standard",
                    "type": "String",
                    PrintsAsType(): "Integer",
                }
            },
        },
        "command": {"name": "CreateOrder", "fields": {}},
        "event": {"name": "OrderCreated", "fields": {}},
    }

    with pytest.raises(SliceGeneratorError) as exc_info:
        SliceFragment.from_mapping(mapping)

    assert "entry keyed by" in str(exc_info.value)


_VERIFY_PACKAGE = "scaffolded"

# The tests below copy these test files into a generated project and run them.
_CHECKS = Path(__file__).parent / "project_checks"


def _generate_project(tmp_path: Path) -> Path:
    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    result = CliRunner().invoke(
        app,
        ["new", _VERIFY_PACKAGE, "-o", str(out), "--defaults", "--skip-setup"],
    )
    assert result.exit_code == 0, f"protean new failed: {result.output}"
    return out / _VERIFY_PACKAGE


def _materialize(project: Path, plan) -> None:
    for op in plan.operations:
        assert isinstance(op, CreateFileOperation)
        target = project / op.path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(op.content)


def test_fragment_driven_slice_verifies_green(tmp_path):
    """``protean verify`` runs init, check and the project's pytest suite in a subprocess.

    The project comes from ``protean new``.
    """
    project = _generate_project(tmp_path)

    # Bounded String, Integer and Date fields join a plain String. A pass then shows
    # that those declarations register and validate in a real domain, beyond
    # compiling.
    fields = {
        "name": _STR_100,
        "quantity": IRField(kind="standard", type="Integer", required=True),
        "note": IRField(kind="standard", type="String", required=True, max_length=500),
        "available_on": IRField(kind="standard", type="Date", required=True),
    }
    fragment = SliceFragment(
        aggregate=SliceElement("Item", dict(fields)),
        command=SliceElement("CreateItem", dict(fields)),
        event=SliceElement("ItemCreated", {"item_id": _STR_PLAIN, **fields}),
    )
    plan = generate_slice_plan(fragment, _VERIFY_PACKAGE, project_root=project)
    _materialize(project, plan)

    # Without the slice on disk, a pass would cover only the base project.
    assert (project / "src/scaffolded/item/aggregate_base.py").is_file()

    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "protean",
            "verify",
            "-d",
            "src/scaffolded/domain.py:scaffolded",
            "--path",
            ".",
        ],
        cwd=project,
        env=project_env(project),
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )

    assert completed.returncode == 0, (
        "protean verify must pass on a fragment-driven slice:\n"
        f"{completed.stdout}\n{completed.stderr}"
    )


def test_parsed_model_slice_verifies_green(tmp_path):
    """``protean new --from-model`` runs the same parse, read and promote steps."""
    project = _generate_project(tmp_path)
    model = textwrap.dedent(
        """\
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

        projector ItemProjector:
            for ItemSummary
            consumes ItemCreated
        """
    )

    fragment = SliceFragment.from_mapping(parse_model(model))
    plan = generate_slice_plan(fragment, _VERIFY_PACKAGE, project_root=project)
    _materialize(project, plan)

    assert (project / "src/scaffolded/item/projectors.py").is_file()

    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "protean",
            "verify",
            "-d",
            "src/scaffolded/domain.py:scaffolded",
            "--path",
            ".",
        ],
        cwd=project,
        env=project_env(project),
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )

    assert completed.returncode == 0, (
        "protean verify must pass on a slice generated from a parsed model:\n"
        f"{completed.stdout}\n{completed.stderr}"
    )


def test_slice_whose_fields_take_framework_names_runs(tmp_path):
    """The generator leaves the name ``field`` free for an unbounded field.

    ``field`` is an imported factory. An unbounded field renders as a bare annotation
    with no ``=``. It does not bind the name in the class body, so the next declaration
    still reads the factory.
    """
    project = _generate_project(tmp_path)

    fields = {
        "name": _STR_100,
        "field": _STR_PLAIN,
        "note": IRField(kind="standard", type="String", required=True, max_length=50),
    }
    fragment = SliceFragment(
        aggregate=SliceElement("Thing", dict(fields)),
        command=SliceElement("CreateThing", dict(fields)),
        event=SliceElement(
            "ThingCreated",
            {"thing_id": _STR_PLAIN, **fields},
        ),
    )
    plan = generate_slice_plan(fragment, _VERIFY_PACKAGE, project_root=project)
    _materialize(project, plan)

    base = (project / "src/scaffolded/thing/aggregate_base.py").read_text()
    assert "    thing_id: ThingId = auto(identifier=True)\n    field: str\n" in base
    assert "note: str = field(max_length=50)" in base

    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "protean",
            "verify",
            "-d",
            "src/scaffolded/domain.py:scaffolded",
            "--path",
            ".",
        ],
        cwd=project,
        env=project_env(project),
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )
    assert completed.returncode == 0, (
        "protean verify must pass on a slice whose fields take framework names:\n"
        f"{completed.stdout}\n{completed.stderr}"
    )

    # ``verify`` shows the elements register. Driving the command shows the
    # aggregate is stored with every field.
    driven = run_tests_in(
        project, [_CHECKS / "test_framework_named_fields.py"], "tests/scaffolded"
    )

    assert driven.returncode == 0, driven.stdout + driven.stderr
    assert passed_count(driven) == 2, driven.stdout


def test_slice_whose_command_takes_a_framework_import_name_runs(tmp_path):
    """A class name collides only where the name is bound in the same module.

    A command named ``Aggregate`` is valid: ``aggregate_base.py`` imports the base
    ``Aggregate`` but not the command, and ``command_handlers.py`` imports the
    command but not the base class.
    """
    project = _generate_project(tmp_path)

    fields = {"name": _STR_100}
    fragment = SliceFragment(
        aggregate=SliceElement("Crate", dict(fields)),
        command=SliceElement("Aggregate", dict(fields)),
        event=SliceElement("CrateCreated", {"crate_id": _STR_PLAIN, **fields}),
    )
    plan = generate_slice_plan(fragment, _VERIFY_PACKAGE, project_root=project)
    _materialize(project, plan)

    assert (
        'class Aggregate(Command, part_of="Crate"):'
        in (project / "src/scaffolded/crate/commands.py").read_text()
    )
    assert (
        "class CrateBase(Aggregate, abstract=True):"
        in (project / "src/scaffolded/crate/aggregate_base.py").read_text()
    )

    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "protean",
            "verify",
            "-d",
            "src/scaffolded/domain.py:scaffolded",
            "--path",
            ".",
        ],
        cwd=project,
        env=project_env(project),
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )
    assert completed.returncode == 0, (
        "protean verify must pass on a slice whose command takes a framework import "
        f"name:\n{completed.stdout}\n{completed.stderr}"
    )
