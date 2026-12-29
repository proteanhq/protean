"""An Enum field holds the member and a ``uuid.UUID`` field holds a ``UUID`` object.

Pydantic converts the raw value on every element kind. ``to_dict()`` writes the
member's value and the UUID's RFC 4122 text, and the stored form that every
adapter receives is the same plain value.
"""

import enum
import json
import uuid
from typing import Any

import pytest

from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    ProcessManager,
    Projection,
    Query,
    ValueObject,
    handle,
)
from protean.exceptions import ValidationError
from protean.fields import auto, field
from protean.fields.embedded import _ShadowField
from protean.fields.resolved import enum_value_type, serialize_custom_value
from protean.utils.reflection import attributes, fields


class Color(enum.Enum):
    RED = "red"
    BLUE = "blue"


class Size(enum.Enum):
    SMALL = 1
    LARGE = 2


class Holder(Aggregate):
    name: str | None = None


class HolderCreated(Event, part_of=Holder):
    holder_id: str | None = None


class Board(Projection):
    board_id: str = auto(identifier=True)


KINDS = [
    "aggregate",
    "entity",
    "value_object",
    "command",
    "event",
    "projection",
    "query",
    "process_manager",
]


def _build(test_domain, kind: str) -> type:
    """Register a class of ``kind`` with ``color`` and ``ref`` fields and return it."""
    test_domain.register(Holder)
    test_domain.register(HolderCreated)
    namespace: dict[str, Any] = {
        "__annotations__": {"color": Color | None, "ref": uuid.UUID | None},
        "color": None,
        "ref": None,
    }
    options: dict[str, Any] = {}
    base: type

    if kind == "aggregate":
        base = Aggregate
    elif kind == "entity":
        base, options = Entity, {"part_of": Holder}
    elif kind == "value_object":
        base = ValueObject
    elif kind == "command":
        base, options = Command, {"part_of": Holder}
    elif kind == "event":
        base, options = Event, {"part_of": Holder}
    elif kind == "projection":
        base = Projection
        namespace["__annotations__"]["subject_id"] = str
        namespace["subject_id"] = field(identifier=True, max_length=255)
    elif kind == "query":
        test_domain.register(Board)
        base, options = Query, {"part_of": Board}
    else:
        base = ProcessManager
        options = {"stream_categories": ["test::holder"]}
        namespace["__annotations__"]["holder_id"] = str | None
        namespace["holder_id"] = None

        @handle(HolderCreated, start=True, correlate="holder_id")
        def on_created(self, event: HolderCreated) -> None:
            self.holder_id = event.holder_id

        namespace["on_created"] = on_created

    cls = type("Subject", (base,), namespace, **options)
    test_domain.register(cls)
    test_domain.init(traverse=False)
    return cls


def _construct(cls: type, **kwargs: Any) -> Any:
    if issubclass(cls, Projection):
        kwargs.setdefault("subject_id", "1")
    return cls(**kwargs)


class TestConversionOnEveryElementKind:
    @pytest.mark.parametrize("kind", KINDS)
    def test_a_raw_value_gives_the_enum_member(self, test_domain, kind):
        cls = _build(test_domain, kind)

        assert _construct(cls, color="red").color is Color.RED

    @pytest.mark.parametrize("kind", KINDS)
    def test_a_value_outside_the_enum_raises(self, test_domain, kind):
        cls = _build(test_domain, kind)

        with pytest.raises(ValidationError) as exc:
            _construct(cls, color="green")

        assert "color" in exc.value.messages

    @pytest.mark.parametrize("kind", KINDS)
    def test_a_uuid_string_gives_a_uuid_object(self, test_domain, kind):
        cls = _build(test_domain, kind)
        text = str(uuid.uuid4())

        instance = _construct(cls, ref=text)

        assert type(instance.ref) is uuid.UUID
        assert str(instance.ref) == text

    @pytest.mark.parametrize("kind", KINDS)
    def test_a_string_that_is_not_a_uuid_raises(self, test_domain, kind):
        cls = _build(test_domain, kind)

        with pytest.raises(ValidationError) as exc:
            _construct(cls, ref="not-a-uuid")

        assert "ref" in exc.value.messages


class Swatch(Aggregate):
    color: Color | None = None
    size: Size | None = None
    ref: uuid.UUID | None = None
    colors: list[Color] = field(default_factory=list)
    sizes: list[Size] = field(default_factory=list)
    refs: list[uuid.UUID] = field(default_factory=list)
    maybe_refs: list[uuid.UUID | None] = field(default_factory=list)
    refs_by_key: dict[str, uuid.UUID | None] = field(default_factory=dict)


class Tag(ValueObject):
    color: Color | None = None
    ref: uuid.UUID | None = None


class Tagged(Aggregate):
    tag: Tag | None = None


@pytest.fixture
def swatch_domain(test_domain):
    test_domain.register(Swatch)
    test_domain.register(Tagged)
    test_domain.register(Tag)
    test_domain.init(traverse=False)
    return test_domain


@pytest.mark.usefixtures("swatch_domain")
class TestToDict:
    def test_writes_the_member_value_and_the_uuid_text(self):
        ref = uuid.uuid4()
        swatch = Swatch(color=Color.RED, size=Size.SMALL, ref=ref)

        data = swatch.to_dict()

        assert data["color"] == "red"
        assert data["size"] == 1
        assert data["ref"] == str(ref)
        assert json.loads(json.dumps(data))["ref"] == str(ref)

    def test_writes_lists_item_by_item(self):
        refs = [uuid.uuid4(), uuid.uuid4()]
        swatch = Swatch(colors=[Color.RED, Color.BLUE], sizes=[Size.LARGE], refs=refs)

        data = swatch.to_dict()

        assert data["colors"] == ["red", "blue"]
        assert data["sizes"] == [2]
        assert data["refs"] == [str(ref) for ref in refs]

    def test_writes_none_for_an_unset_field(self):
        data = Swatch().to_dict()

        assert data["color"] is None
        assert data["ref"] is None


@pytest.mark.usefixtures("swatch_domain")
class TestStoredForm:
    def test_an_enum_member_gives_its_value(self):
        assert serialize_custom_value(fields(Swatch)["color"], Color.RED) == "red"
        assert serialize_custom_value(fields(Swatch)["size"], Size.SMALL) == 1

    def test_a_uuid_gives_its_text(self):
        ref = uuid.uuid4()

        assert serialize_custom_value(fields(Swatch)["ref"], ref) == str(ref)

    def test_a_uuid_string_gives_the_canonical_text(self):
        ref = uuid.uuid4()
        field_obj = fields(Swatch)["ref"]

        assert serialize_custom_value(field_obj, str(ref).upper()) == str(ref)
        assert serialize_custom_value(field_obj, ref.hex) == str(ref)

    def test_a_string_that_is_not_a_uuid_is_unchanged(self):
        assert serialize_custom_value(fields(Swatch)["ref"], "abc") == "abc"

    def test_a_string_on_a_field_without_uuids_is_unchanged(self):
        text = str(uuid.uuid4()).upper()

        assert serialize_custom_value(fields(Swatch)["color"], text) == text

    def test_list_items_are_converted(self):
        refs = [uuid.uuid4(), uuid.uuid4()]

        assert serialize_custom_value(
            fields(Swatch)["colors"], [Color.RED, Color.BLUE]
        ) == ["red", "blue"]
        assert serialize_custom_value(fields(Swatch)["refs"], refs) == [
            str(ref) for ref in refs
        ]
        assert serialize_custom_value(fields(Swatch)["refs"], [refs[0].hex]) == [
            str(refs[0])
        ]

    def test_nullable_uuid_items_take_the_canonical_text(self):
        ref = uuid.uuid4()

        assert serialize_custom_value(
            fields(Swatch)["maybe_refs"], [str(ref).upper(), None]
        ) == [str(ref), None]
        assert serialize_custom_value(
            fields(Swatch)["refs_by_key"], {"a": ref.hex}
        ) == {"a": str(ref)}

    def test_tuple_items_are_converted(self):
        assert serialize_custom_value(
            fields(Swatch)["color"], (Color.RED, Color.BLUE)
        ) == ("red", "blue")

    def test_dict_values_are_converted(self):
        assert serialize_custom_value(
            fields(Swatch)["color"], {"a": Color.RED, "b": Size.LARGE}
        ) == {"a": "red", "b": 2}

    def test_an_identifier_keeps_the_object(self):
        ref = uuid.uuid4()

        assert serialize_custom_value(fields(Swatch)["id"], ref) is ref

    def test_a_shadow_field_takes_the_form_of_its_field(self):
        ref = uuid.uuid4()
        tag_color = attributes(Tagged)["tag_color"]
        tag_ref = attributes(Tagged)["tag_ref"]
        assert isinstance(tag_color, _ShadowField)

        assert serialize_custom_value(tag_color, Color.RED) == "red"
        assert serialize_custom_value(tag_ref, ref) == str(ref)

    def test_a_raw_value_and_a_flag_are_unchanged(self):
        assert serialize_custom_value(fields(Swatch)["color"], "red") == "red"
        assert serialize_custom_value(fields(Swatch)["color"], True) is True

    def test_a_value_object_field_keeps_its_value(self):
        tag = Tag(color=Color.RED)

        assert serialize_custom_value(fields(Tagged)["tag"], tag) is tag


class TestEnumValueType:
    def test_gives_the_type_of_the_values(self):
        assert enum_value_type(Color) is str
        assert enum_value_type(Size) is int

    def test_reads_an_int_enum_by_its_values(self):
        class Grade(enum.IntEnum):
            LOW = 1

        class Tone(enum.StrEnum):
            DARK = "dark"

        assert enum_value_type(Grade) is int
        assert enum_value_type(Tone) is str

    def test_gives_none_for_a_type_that_is_not_an_enum(self):
        assert enum_value_type(str) is None
        assert enum_value_type(uuid.UUID) is None
        assert enum_value_type(None) is None

    def test_gives_none_for_mixed_values(self):
        class Mixed(enum.Enum):
            NAMED = "named"
            NUMBERED = 1

        assert enum_value_type(Mixed) is None
