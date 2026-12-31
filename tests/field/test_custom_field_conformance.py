"""The conformance tests run the worked example from the custom-fields reference page through the harness.

A broken recipe on the page then fails here.
"""

from __future__ import annotations

import datetime
import importlib.util
import itertools
import os
import sys
from collections.abc import Iterator
from types import ModuleType
from typing import Annotated, Any

import pytest

import protean.fields
import protean.fields.simple
from protean import Aggregate, Entity, ValueObject
from protean.core.value_object import _value_object_from_entity
from protean.exceptions import (
    IncorrectUsageError,
    ObjectNotFoundError,
    ValidationError,
)
from protean.fields import HasOne, String, auto, field
from protean.fields import ValueObject as ValueObjectField
from protean.integrations.pytest.custom_field_conformance import (
    run_custom_field_conformance,
)
from protean.utils.reflection import fields
from tests.docs.support import close_added_examples, load_example

# The docs_src path has hyphens, so the worked example loads by file path. The
# reference page's test module loads its own copy of the guide's module, outside
# ``sys.modules``, so no domain that claims the guide's folder takes its classes.
_docs_src = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../docs_src"))
_conformance_spec = importlib.util.spec_from_file_location(
    "docs_src_reference_testing_conformance_002",
    os.path.join(_docs_src, "reference", "testing", "conformance", "002", "domain.py"),
)
assert _conformance_spec is not None and _conformance_spec.loader is not None
_conformance_example = importlib.util.module_from_spec(_conformance_spec)
_conformance_spec.loader.exec_module(_conformance_example)
# The guide's module initializes its domain, which then claims the guide's
# folder. Closing it releases the folder for the domains the tests load.
_conformance_example._example.domain.close()

Color = _conformance_example.Color
parse_color = _conformance_example.parse_color
color_to_hex = _conformance_example.color_to_hex


@pytest.fixture
def worked_example() -> Iterator[ModuleType]:
    """Load the guide's example, which initializes its domain, and close it after the test.

    A class of the example that outlived the test would join the next domain
    that claims the example's folder, such as the one the docs tests load.
    """
    before = set(sys.modules)
    try:
        yield load_example(
            "guides/domain-definition/fields/custom-fields/001/domain.py"
        )
    finally:
        close_added_examples(before)


# The tests use their own Point type, so they do not depend on the docs
# example's Color. It has no ``to_dict()``, so only the serializer can give the
# stored form.
class Point:
    __slots__ = ("x", "y")

    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Point) and (other.x, other.y) == (self.x, self.y)

    def __repr__(self) -> str:
        return f"Point({self.x}, {self.y})"


def parse_point(value: object) -> Point:
    if isinstance(value, Point):
        return value
    if isinstance(value, str):
        x, _, y = value.partition(",")
        return Point(int(x), int(y))
    raise ValueError(f"cannot parse {value!r} as a Point")


def point_text(point: Point) -> str:
    return f"{point.x},{point.y}"


def parse_packed_point(value: object) -> Point:
    if isinstance(value, int):
        return Point(*divmod(value, 100))
    return parse_point(value)


def pack_point(point: Point) -> int:
    return point.x * 100 + point.y


def _point_field(**options: Any) -> Any:
    return field(converter=parse_point, serializer=point_text, **options)


def _unique_point_field(**options: Any) -> Any:
    # A unique field refuses a serializer that returns ``str``.
    return field(
        converter=parse_packed_point, serializer=pack_point, unique=True, **options
    )


type SharedPoint = Annotated[Point, field(converter=parse_point, serializer=point_text)]


def reject_origin(point: Point) -> None:
    if point == Point(0, 0):
        raise ValueError("the origin is not allowed")


# The probes record what each stage receives. A test clears its log first.
_parser_calls: list[object] = []
_validator_seen: list[object] = []


def probing_parser(value: object) -> Point:
    _parser_calls.append(value)
    return parse_point(value)


def probing_validator(value: object) -> None:
    _validator_seen.append(value)


class Marker(Aggregate):
    at: Point = _point_field()


class MarkerWithOptionalPoint(Aggregate):
    at: Point | None = _point_field(default=None)


class MarkerRejectingOrigin(Aggregate):
    at: Point = _point_field(validators=[reject_origin])


class MarkerWithProbingParser(Aggregate):
    at: Point | None = field(
        default=None, converter=probing_parser, serializer=point_text
    )


class MarkerWithProbingValidator(Aggregate):
    at: Point = _point_field(validators=[probing_validator])


class MarkerWithDefault(Aggregate):
    at: Point = _point_field(default=Point(0, 0))


class MarkerWithUniquePoint(Aggregate):
    at: Point = _unique_point_field()


class MarkerWithFactEvents(Aggregate, fact_events=True):
    at: Point = _point_field()


class Location(ValueObject):
    at: Point = _point_field()


class MarkerWithLocation(Aggregate):
    label: str = String(max_length=50)
    place = ValueObjectField(Location)


class Route(Aggregate, fact_events=True):
    label: str = String(required=True)
    stop = HasOne("Waypoint")


class Waypoint(Entity, part_of=Route):
    at: Point = _point_field()


Place = _value_object_from_entity(Marker)


class Trip(Aggregate):
    label: str = String(max_length=50)
    place = ValueObjectField(Place)


class TestCustomIsRemoved:
    def test_importing_custom_raises(self):
        with pytest.raises(ImportError, match="Custom"):
            from protean.fields import Custom  # noqa: F401

    def test_the_package_and_the_simple_module_do_not_name_it(self):
        assert "Custom" not in protean.fields.__all__
        assert not hasattr(protean.fields.simple, "Custom")

    def test_auto_still_comes_from_the_same_module(self):
        assert protean.fields.simple.auto is auto


class TestConvertedField:
    def test_cast_parses_raw_input(self, test_domain):
        test_domain.register(Marker)

        test_domain.init(traverse=False)

        marker = Marker(at="3,4")
        assert marker.at == Point(3, 4)

    def test_existing_instance_passes_through(self, test_domain):
        test_domain.register(Marker)

        test_domain.init(traverse=False)

        marker = Marker(at=Point(1, 2))
        assert marker.at == Point(1, 2)

    def test_invalid_raw_value_is_rejected(self, test_domain):
        test_domain.register(Marker)

        test_domain.init(traverse=False)

        with pytest.raises(ValidationError):
            Marker(at="not-a-point")

    def test_optional_field_left_unset_is_none(self, test_domain):
        test_domain.register(MarkerWithOptionalPoint)

        test_domain.init(traverse=False)

        marker = MarkerWithOptionalPoint()
        assert marker.at is None

    def test_required_field_rejects_missing_value(self, test_domain):
        test_domain.register(Marker)

        test_domain.init(traverse=False)

        with pytest.raises(ValidationError):
            Marker()


class TestCustomValidationOrder:
    """Empty, then cast, then the functions in ``validators``."""

    def test_empty_short_circuits_before_cast(self, test_domain):
        # An optional field left unset is None; the cast is never called, so it
        # cannot fail on the missing value.
        test_domain.register(MarkerWithOptionalPoint)

        test_domain.init(traverse=False)

        assert MarkerWithOptionalPoint().at is None

    def test_validator_runs_after_cast(self, test_domain):
        # The validator sees the parsed Point (the cast ran first) and can
        # reject it. This is the "validators" stage of the order.
        test_domain.register(MarkerRejectingOrigin)

        test_domain.init(traverse=False)

        # Cast succeeds, then the validator accepts a non-origin point.
        assert MarkerRejectingOrigin(at="1,1").at == Point(1, 1)
        # Cast succeeds, then the validator rejects the origin.
        with pytest.raises(ValidationError):
            MarkerRejectingOrigin(at="0,0")


class TestCustomValidationOrderProbes:
    """Prove the stage each callable runs at, not just the final value.

    The final value does not show which input each stage received. These fields
    carry probes that record it.
    """

    def test_parser_is_never_called_for_a_missing_optional_value(self, test_domain):
        _parser_calls.clear()

        test_domain.register(MarkerWithProbingParser)

        test_domain.init(traverse=False)

        assert MarkerWithProbingParser().at is None
        assert _parser_calls == [], (
            f"the parser ran on a missing value: {_parser_calls!r}"
        )

        MarkerWithProbingParser(at="3,4")
        assert _parser_calls == ["3,4"], (
            f"the parser did not see the raw value: {_parser_calls!r}"
        )

    def test_validator_receives_the_parsed_instance(self, test_domain):
        _validator_seen.clear()

        test_domain.register(MarkerWithProbingValidator)

        test_domain.init(traverse=False)

        MarkerWithProbingValidator(at="3,4")
        assert _validator_seen == [Point(3, 4)], (
            f"the validator did not receive the parsed instance: {_validator_seen!r}"
        )
        assert isinstance(_validator_seen[0], Point)


class TestCustomReflection:
    def test_resolved_field_reports_required_and_the_serialized_value(
        self, test_domain
    ):
        test_domain.register(Marker)

        test_domain.init(traverse=False)

        resolved = fields(Marker)["at"]
        assert resolved.required is True
        assert resolved.as_dict(Point(3, 4)) == "3,4"
        assert Marker(at="3,4").to_dict()["at"] == "3,4"


class TestCustomDefault:
    def test_optional_field_falls_back_to_its_default(self, test_domain):
        test_domain.register(MarkerWithDefault)

        test_domain.init(traverse=False)

        assert MarkerWithDefault().at == Point(0, 0)
        assert MarkerWithDefault(at="3,4").at == Point(3, 4)

    def test_a_field_with_a_default_passes_conformance(self):
        run_custom_field_conformance(
            Point,
            _point_field(default=Point(0, 0)),
            valid_input="3,4",
            expected=Point(3, 4),
            invalid_input="garbage",
        )

    def test_a_field_with_a_raw_default_passes_conformance(self):
        run_custom_field_conformance(
            Point,
            _point_field(default="0,0"),
            valid_input="3,4",
            expected=Point(3, 4),
            invalid_input="garbage",
        )

    def test_a_field_with_a_default_factory_passes_conformance(self):
        run_custom_field_conformance(
            Point,
            _point_field(default_factory=lambda: Point(1, 1)),
            valid_input="3,4",
            expected=Point(3, 4),
            invalid_input="garbage",
        )


class TestCustomAtTheAdapterBoundary:
    """What an adapter is handed for a custom field.

    Every adapter's ``from_entity`` goes through ``_entity_to_dict``. A driver or
    an index mapping only takes plain values, so the custom instance is
    serialized there, and reading it back parses it again.
    """

    def test_model_dict_holds_the_serialized_value(self, test_domain):
        test_domain.register(Marker)

        test_domain.init(traverse=False)

        with test_domain.domain_context():
            model_cls = test_domain.repository_for(Marker)._dao.database_model_cls
            record = model_cls.from_entity(Marker(at="3,4"))
            assert record["at"] == "3,4"

    def test_unique_lookup_uses_the_serialized_value(self, test_domain):
        test_domain.register(MarkerWithUniquePoint)

        test_domain.init(traverse=False)

        with test_domain.domain_context():
            repository = test_domain.repository_for(MarkerWithUniquePoint)
            repository.add(MarkerWithUniquePoint(at="3,4"))

            # The duplicate is found even though the filter carries a live Point
            # while the store holds the serialized 304.
            with pytest.raises(ValidationError):
                repository.add(MarkerWithUniquePoint(at="3,4"))

    def test_filter_accepts_an_instance_and_a_raw_value(self, test_domain):
        test_domain.register(Marker)

        test_domain.init(traverse=False)

        with test_domain.domain_context():
            repository = test_domain.repository_for(Marker)
            repository.add(Marker(at="3,4"))

            dao = repository._dao
            assert dao.find_by(at=Point(3, 4)).at == Point(3, 4)
            assert dao.find_by(at="3,4").at == Point(3, 4)
            with pytest.raises(ObjectNotFoundError):
                dao.find_by(at=Point(4, 3))

    def test_custom_field_inside_a_value_object_is_serialized(self, test_domain):
        # An embedded value object is flattened into shadow attributes, and the
        # shadow attribute is what the adapter is handed. It carries the real
        # field, so the custom value is serialized there too.
        test_domain.register(Location)

        test_domain.register(MarkerWithLocation)

        test_domain.init(traverse=False)

        with test_domain.domain_context():
            repository = test_domain.repository_for(MarkerWithLocation)
            model_cls = repository._dao.database_model_cls
            marker = MarkerWithLocation(label="home", place=Location(at="3,4"))
            assert model_cls.from_entity(marker)["place_at"] == "3,4"

            repository.add(marker)
            assert repository.get(marker.id).place.at == Point(3, 4)


class TestCustomFieldProjectsToValueObject:
    """A custom field must survive projection into a value object.

    ``_value_object_from_entity`` copies an entity's fields into a generated
    value object, and fact-event generation projects a child entity through the
    same path. The class has no Pydantic schema of its own, so each copy needs
    the field's converter.
    """

    def test_value_object_from_entity_projects_a_custom_field(self, test_domain):
        # A fact event class goes through this function, so on an aggregate with a
        # custom field it must build the VO and keep the field parseable.
        test_domain.register(Marker)

        test_domain.init(traverse=False)

        VO = _value_object_from_entity(Marker)
        projected = VO(at="3,4")
        assert projected.at == Point(3, 4)

    def test_custom_field_on_child_entity_of_fact_event_aggregate(self, test_domain):
        # A custom field on a child entity of a fact_events aggregate round-trips
        # through save, reload, and event replay. ``domain.init()`` builds the
        # fact event, which projects the child entity into a VO.
        test_domain.register(Route)
        test_domain.register(Waypoint)
        test_domain.init(traverse=False)

        with test_domain.domain_context():
            route = Route(label="scenic", stop=Waypoint(at="3,4"))
            repository = test_domain.repository_for(Route)
            repository.add(route)

            reloaded = repository.get(route.id)
            assert reloaded.stop.at == Point(3, 4)

            fact_stream = f"{Route.meta_.stream_category}-fact-{route.id}"
            messages = test_domain.event_store.read(fact_stream)
            assert len(messages) > 0
            replayed = messages[-1].to_domain_object()
            assert replayed.stop.at == Point(3, 4)


class TestProjectedCustomFieldKeepsItsConverter:
    """A projected custom field must convert and serialize as its source does.

    ``_value_object_from_entity`` and fact-event generation both rebuild a field
    from the source element's ``FieldInfo``. A copy without the serializer hands
    the adapter a live custom instance.
    """

    def test_projected_value_object_field_serializes(self, test_domain):
        test_domain.register(Marker)

        test_domain.init(traverse=False)

        VO = _value_object_from_entity(Marker)
        assert fields(VO)["at"].has_converter
        assert VO(at="3,4").to_dict() == {"id": None, "at": "3,4"}

    def test_projected_unique_field_serializes(self, test_domain):
        # A unique field is made optional during projection, which rewrites the
        # annotation.
        test_domain.register(MarkerWithUniquePoint)

        test_domain.init(traverse=False)

        VO = _value_object_from_entity(MarkerWithUniquePoint)
        assert VO(at="3,4").at == Point(3, 4)
        assert VO(at="3,4").to_dict()["at"] == 304
        assert VO().at is None

    def test_fact_event_field_serializes(self, test_domain):
        test_domain.register(MarkerWithFactEvents)

        test_domain.init(traverse=False)

        event = MarkerWithFactEvents._fact_event_cls(id="1", at="3,4")
        assert event.at == Point(3, 4)
        assert event.payload["at"] == "3,4"

    def test_embedded_projected_value_object_reaches_the_adapter_serialized(
        self, test_domain
    ):
        # The generated VO embedded in another aggregate is flattened into a
        # shadow attribute, and that is what every adapter's ``from_entity``
        # is handed.
        test_domain.register(Marker)

        test_domain.init(traverse=False)

        test_domain.register(Trip)

        test_domain.init(traverse=False)

        with test_domain.domain_context():
            model_cls = test_domain.repository_for(Trip)._dao.database_model_cls
            record = model_cls.from_entity(Trip(label="home", place=Place(at="3,4")))
            assert record["place_at"] == "3,4"


class TestCallableDefaultConformance:
    """A default factory that returns another value on each call is a conforming field."""

    def test_a_stateful_callable_default_passes_conformance(self):
        counter = itertools.count()

        def next_point() -> Point:
            return Point(next(counter), 0)

        run_custom_field_conformance(
            Point,
            _point_field(default_factory=next_point),
            valid_input="3,4",
            expected=Point(3, 4),
            invalid_input=object(),
        )


class TestWorkedExampleConformance:
    def test_example_field_passes_conformance(self):
        # The test the reference page shows, so the page and this suite cannot
        # drift apart.
        _conformance_example.test_color_field_conformance()

    def test_optional_example_field_passes_conformance(self):
        run_custom_field_conformance(
            Color | None,
            field(default=None, converter=parse_color, serializer=color_to_hex),
            valid_input="#00ff00",
            expected=Color("#00FF00"),
            invalid_input="nope",
        )

    def test_docs_example_palette_round_trips(self, worked_example):
        # Exercise the actual aggregate declared in the docs example, so the page
        # snippet is proven to run end to end, not just a re-declared copy.
        example_domain = worked_example.domain
        Color = worked_example.Color
        Palette = worked_example.Palette
        with example_domain.domain_context():
            palette = Palette(name="sky", brand="#3366ff")
            assert palette.brand == Color("#3366FF")

            repository = example_domain.repository_for(Palette)
            repository.add(palette)

            reloaded = repository.get(palette.id)
            assert reloaded.brand == Color("#3366FF")

            fact_stream = f"{Palette.meta_.stream_category}-fact-{palette.id}"
            messages = example_domain.event_store.read(fact_stream)
            assert len(messages) > 0
            replayed = messages[-1].to_domain_object()
            assert replayed.brand == Color("#3366FF")


class TestConformanceOfASharedType:
    def test_a_shared_type_passes_with_an_empty_field_call(self):
        run_custom_field_conformance(
            SharedPoint,
            field(),
            valid_input="3,4",
            expected=Point(3, 4),
            invalid_input="garbage",
        )

    def test_a_list_of_a_shared_type_passes(self):
        run_custom_field_conformance(
            list[SharedPoint],
            field(default_factory=list),
            valid_input=["3,4"],
            expected=[Point(3, 4)],
            invalid_input=["garbage"],
        )


def drop_y(point: Point) -> str:
    return f"{point.x},0"


def unparsable_text(point: Point) -> str:
    return "nowhere"


def mistyped_text(point: Point) -> str:
    return point  # type: ignore[return-value]


def point_date(point: Point) -> datetime.date:
    return datetime.date(2030, point.x, point.y)


def point_from_date(value: object) -> Point:
    if isinstance(value, datetime.date):
        return Point(value.month, value.day)
    if isinstance(value, str):
        return Point(1, 1)
    raise ValueError(f"cannot read {value!r} as a Point")


def point_from_date_only(value: object) -> Point:
    if isinstance(value, datetime.date):
        return Point(value.month, value.day)
    raise ValueError(f"cannot read {value!r} as a Point")


class TestConformanceHarnessGuards:
    """The harness must fail loudly when a field breaks the contract."""

    @staticmethod
    def _run(annotation: Any, declaration: Any, **values: Any) -> None:
        given = {
            "valid_input": "3,4",
            "expected": Point(3, 4),
            "invalid_input": "garbage",
        }
        run_custom_field_conformance(annotation, declaration, **(given | values))

    def test_rejects_an_argument_not_built_by_field(self):
        with pytest.raises(TypeError, match=r"built by field\(\); got int"):
            self._run(int, 3, valid_input=3, expected=3, invalid_input="x")

    @pytest.mark.parametrize(
        "annotation, valid", [(int, 3), (Location, Location(at="3,4"))]
    )
    def test_rejects_a_field_with_no_converter(self, annotation, valid):
        with pytest.raises(TypeError, match="sets converter and serializer"):
            self._run(annotation, field(), valid_input=valid, expected=valid)

    def test_a_custom_class_with_no_converter_raises_at_class_creation(self):
        with pytest.raises(IncorrectUsageError, match="not a legal field type"):
            self._run(Point, field())

    def test_a_converter_on_a_legal_type_raises_at_class_creation(self):
        with pytest.raises(IncorrectUsageError, match="its annotation is `int`"):
            self._run(int, _point_field())

    def test_flags_a_valid_value_the_field_rejects(self):
        with pytest.raises(AssertionError, match="rejected the valid value"):
            self._run(Point, _point_field(), valid_input="garbage")

    def test_flags_a_cast_to_another_value(self):
        with pytest.raises(AssertionError, match="casting '3,4' produced"):
            self._run(Point, _point_field(), expected=Point(4, 3))

    def test_flags_a_parser_that_accepts_everything(self):
        declaration = field(
            converter=lambda _: Point(9, 9),
            serializer=point_text,
        )
        with pytest.raises(AssertionError, match="was accepted"):
            self._run(Point, declaration, expected=Point(9, 9))

    def test_flags_a_factory_whose_value_the_field_rejects(self):
        declaration = _point_field(default_factory=lambda: "garbage")
        with pytest.raises(AssertionError, match="rejected its own default"):
            self._run(Point, declaration)

    def test_flags_a_serializer_that_loses_part_of_the_value(self):
        declaration = field(converter=parse_point, serializer=drop_y)
        with pytest.raises(
            AssertionError,
            match=r"round trip through a save and a reload .* got Point\(3, 0\)",
        ):
            self._run(Point, declaration)

    def test_flags_a_converter_that_misreads_the_json_form(self):
        # The memory database returns the ``date``, and the fact event holds text.
        declaration = field(converter=point_from_date, serializer=point_date)
        with pytest.raises(
            AssertionError,
            match=r"round trip through the fact event .* got Point\(1, 1\)",
        ):
            self._run(
                Point,
                declaration,
                valid_input=datetime.date(2030, 3, 4),
                invalid_input=5,
            )

    def test_flags_a_serializer_whose_output_the_converter_rejects(self):
        declaration = field(converter=parse_point, serializer=unparsable_text)
        with pytest.raises(AssertionError, match="rejected its stored value"):
            self._run(Point, declaration)

    def test_flags_a_converter_that_rejects_the_json_form(self):
        # The converter takes the stored ``date`` and refuses its JSON text.
        declaration = field(converter=point_from_date_only, serializer=point_date)
        with pytest.raises(AssertionError, match="or the JSON form of that value"):
            self._run(
                Point,
                declaration,
                valid_input=datetime.date(2030, 3, 4),
                invalid_input=5,
            )

    def test_flags_a_converter_that_raises_a_usage_error(self):
        def misused(value: object) -> Point:
            raise IncorrectUsageError("the converter is misused")

        declaration = field(converter=misused, serializer=point_text)
        with pytest.raises(AssertionError, match="the converter is misused"):
            self._run(Point, declaration)

    def test_another_error_of_the_converter_passes_through(self):
        declaration = field(
            converter=lambda value: Point(*map(int, value.split(","))),
            serializer=point_text,
        )
        with pytest.raises(AttributeError, match="split"):
            self._run(Point, declaration, invalid_input=5)

    def test_flags_a_serializer_that_raises_a_validation_error(self):
        def refusing_text(point: Point) -> str:
            raise ValidationError({"sample": ["no text for this point"]})

        declaration = field(converter=parse_point, serializer=refusing_text)
        with pytest.raises(
            AssertionError,
            match="serializer raised ValidationError: .*no text for this point",
        ):
            self._run(Point, declaration)

    @pytest.mark.parametrize("error", [ValueError, TypeError, RuntimeError])
    def test_an_error_of_the_serializer_passes_through(self, error):
        def failing_text(point: Point) -> str:
            raise error("no text for this point")

        declaration = field(converter=parse_point, serializer=failing_text)
        with pytest.raises(error, match="no text for this point"):
            self._run(Point, declaration)

    @pytest.mark.parametrize(
        "error",
        [
            ValueError("no number"),
            AssertionError("no number"),
            ValidationError({"sample": ["no number"]}),
        ],
        ids=lambda error: type(error).__name__,
    )
    def test_an_error_of_a_bounded_serializer_refuses_the_value(self, error):
        def failing_x(point: Point) -> int:
            raise error

        declaration = field(converter=parse_point, serializer=failing_x, min_value=0)
        with pytest.raises(
            AssertionError, match="rejected the valid value .*no number"
        ):
            self._run(Point, declaration)

    def test_a_bounded_serializer_can_refuse_the_invalid_input(self):
        def point_number(point: Point) -> int:
            if point.x > 9 or point.y > 9:
                raise ValueError("each coordinate has one digit")
            return point.x * 10 + point.y

        def point_from_number(value: object) -> Point:
            if isinstance(value, int):
                return Point(*divmod(value, 10))
            return parse_point(value)

        declaration = field(
            converter=point_from_number, serializer=point_number, min_value=0
        )
        self._run(Point, declaration, invalid_input="10,4")

    def test_flags_a_serializer_whose_output_does_not_fit_its_annotation(self):
        declaration = field(converter=parse_point, serializer=mistyped_text)
        with pytest.raises(AssertionError, match="does not fit its return annotation"):
            self._run(Point, declaration)
