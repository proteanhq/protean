"""A field default passes through the field's type validation, like an assigned value.

Covers every element kind that builds a Pydantic model from field specs: aggregates,
entities, commands, events, projections, queries and process managers. Value objects
validate defaults already and have their own tests.
"""

from typing import Any

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.entity import BaseEntity
from protean.core.event import BaseEvent
from protean.core.process_manager import BaseProcessManager
from protean.core.projection import BaseProjection
from protean.core.query import BaseQuery
from protean.exceptions import ValidationError
from protean.fields import Auto, Identifier, Integer, String
from protean.utils.mixins import handle

KINDS = [
    "aggregate",
    "entity",
    "command",
    "event",
    "projection",
    "query",
    "process_manager",
]


class Holder(BaseAggregate):
    name = String()


class HolderCreated(BaseEvent):
    holder_id = Identifier()


class Board(BaseProjection):
    board_id = Identifier(identifier=True)


def _build(test_domain, kind: str, fields: dict[str, Any]) -> type:
    """Register a class of ``kind`` that declares ``fields`` and return it."""
    test_domain.register(Holder)
    test_domain.register(HolderCreated, part_of=Holder)
    namespace = dict(fields)

    if kind == "aggregate":
        cls = type("Subject", (BaseAggregate,), namespace)
        test_domain.register(cls)
    elif kind == "entity":
        cls = type("Subject", (BaseEntity,), namespace)
        test_domain.register(cls, part_of=Holder)
    elif kind == "command":
        cls = type("Subject", (BaseCommand,), namespace)
        test_domain.register(cls, part_of=Holder)
    elif kind == "event":
        cls = type("Subject", (BaseEvent,), namespace)
        test_domain.register(cls, part_of=Holder)
    elif kind == "projection":
        namespace["subject_id"] = Identifier(identifier=True)
        cls = type("Subject", (BaseProjection,), namespace)
        test_domain.register(cls)
    elif kind == "query":
        test_domain.register(Board)
        cls = type("Subject", (BaseQuery,), namespace)
        test_domain.register(cls, part_of=Board)
    else:
        namespace["holder_id"] = Identifier()

        @handle(HolderCreated, start=True, correlate="holder_id")
        def on_created(self, event: HolderCreated) -> None:
            self.holder_id = event.holder_id

        namespace["on_created"] = on_created
        cls = type("Subject", (BaseProcessManager,), namespace)
        test_domain.register(cls, stream_categories=["test::holder"])

    test_domain.init(traverse=False)
    return cls


def _construct(cls: type, **kwargs: Any) -> Any:
    # A projection needs its identifier. The other kinds generate or skip theirs.
    if issubclass(cls, BaseProjection):
        kwargs.setdefault("subject_id", "1")
    return cls(**kwargs)


BAD_DEFAULTS = [
    pytest.param(String(default=5), id="string-default-int"),
    pytest.param(Integer(default="many"), id="integer-default-word"),
    pytest.param(String(default=lambda: 7), id="string-callable-default-int"),
]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("field", BAD_DEFAULTS)
def test_a_default_of_the_wrong_type_raises_at_creation(test_domain, kind, field):
    cls = _build(test_domain, kind, {"qty": field})

    with pytest.raises(ValidationError) as exc:
        _construct(cls)

    assert "qty" in exc.value.messages


def test_a_process_manager_reports_a_value_of_the_wrong_type_by_field(test_domain):
    cls = _build(test_domain, "process_manager", {"qty": Integer()})

    with pytest.raises(ValidationError) as exc:
        _construct(cls, qty="many")

    assert list(exc.value.messages) == ["qty"]


@pytest.mark.parametrize("kind", KINDS)
def test_a_valid_default_applies_unchanged(test_domain, kind):
    cls = _build(test_domain, kind, {"label": String(default="draft")})

    assert _construct(cls).label == "draft"


@pytest.mark.parametrize("kind", KINDS)
def test_a_default_is_coerced_like_an_assigned_value(test_domain, kind):
    cls = _build(test_domain, kind, {"qty": Integer(default="3")})

    from_default = _construct(cls).qty
    assert from_default == 3
    assert isinstance(from_default, int)
    assert from_default == _construct(cls, qty="3").qty


@pytest.mark.parametrize("kind", KINDS)
def test_an_optional_field_without_a_default_starts_as_none(test_domain, kind):
    cls = _build(test_domain, kind, {"note": String()})

    assert _construct(cls).note is None


@pytest.mark.parametrize("kind", KINDS)
def test_a_default_of_none_starts_as_none(test_domain, kind):
    cls = _build(test_domain, kind, {"note": String(default=None)})

    assert _construct(cls).note is None


def test_an_identifier_with_a_default_of_none_starts_as_none(test_domain):
    # The database assigns this identifier, so the object holds None until then.
    cls = _build(
        test_domain, "aggregate", {"code": Identifier(identifier=True, default=None)}
    )

    assert _construct(cls).code is None


def test_an_auto_increment_identifier_starts_as_none(test_domain):
    cls = _build(
        test_domain,
        "aggregate",
        {"number": Auto(identifier=True, increment=True)},
    )

    assert _construct(cls).number is None
