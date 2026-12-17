"""Enum and ``uuid.UUID`` fields round-trip and filter on every database adapter."""

import enum
import uuid

import pytest

from protean import Aggregate, Projection, ValueObject
from protean.fields import Identifier, field
from protean.fields import ValueObject as ValueObjectField
from protean.utils.query import Q


class Color(enum.Enum):
    RED = "red"
    BLUE = "blue"


class Size(enum.Enum):
    SMALL = 1
    LARGE = 2


class Tag(ValueObject):
    color: Color | None = None
    ref: uuid.UUID | None = None


class Swatch(Aggregate):
    color: Color | None = None
    size: Size | None = None
    ref: uuid.UUID | None = None
    colors: list[Color] = field(default_factory=list)
    sizes: list[Size] = field(default_factory=list)
    refs: list[uuid.UUID] = field(default_factory=list)
    tag = ValueObjectField(Tag)


class Palette(Projection):
    palette_id = Identifier(identifier=True)
    color: Color | None = None
    ref: uuid.UUID | None = None


def make_swatch(**kwargs):
    """Return a ``Swatch`` with every list set.

    Elasticsearch loads an empty list as a missing field, which the list field
    refuses, so every list holds an item.
    """
    kwargs.setdefault("colors", [Color.BLUE])
    kwargs.setdefault("sizes", [Size.SMALL])
    kwargs.setdefault("refs", [uuid.uuid4()])
    return Swatch(**kwargs)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Tag)
    test_domain.register(Swatch)
    test_domain.register(Palette)
    test_domain.init(traverse=False)


@pytest.mark.basic_storage
class TestRoundTrip:
    def test_an_aggregate_loads_members_and_uuid_objects(self, test_domain):
        ref = uuid.uuid4()
        refs = [uuid.uuid4(), uuid.uuid4()]
        repo = test_domain.repository_for(Swatch)
        swatch = make_swatch(
            color=Color.RED,
            size=Size.SMALL,
            ref=ref,
            colors=[Color.RED, Color.BLUE],
            sizes=[Size.LARGE, Size.SMALL],
            refs=refs,
        )
        repo.add(swatch)

        loaded = repo.get(swatch.id)

        assert loaded.color is Color.RED
        assert loaded.size is Size.SMALL
        assert type(loaded.ref) is uuid.UUID
        assert loaded.ref == ref
        assert loaded.colors == [Color.RED, Color.BLUE]
        assert all(isinstance(item, Color) for item in loaded.colors)
        assert loaded.sizes == [Size.LARGE, Size.SMALL]
        assert all(isinstance(item, Size) for item in loaded.sizes)
        assert loaded.refs == refs
        assert all(type(item) is uuid.UUID for item in loaded.refs)

    def test_an_embedded_value_object_loads_a_member_and_a_uuid(self, test_domain):
        ref = uuid.uuid4()
        repo = test_domain.repository_for(Swatch)
        swatch = make_swatch(tag=Tag(color=Color.RED, ref=ref))
        repo.add(swatch)

        loaded = repo.get(swatch.id)

        assert loaded.tag.color is Color.RED
        assert type(loaded.tag.ref) is uuid.UUID
        assert loaded.tag.ref == ref

    def test_a_projection_loads_a_member_and_a_uuid(self, test_domain):
        ref = uuid.uuid4()
        repo = test_domain.repository_for(Palette)
        repo.add(Palette(palette_id="p1", color=Color.RED, ref=ref))

        loaded = repo.get("p1")

        assert loaded.color is Color.RED
        assert type(loaded.ref) is uuid.UUID
        assert loaded.ref == ref


@pytest.mark.basic_storage
class TestFilters:
    @pytest.fixture
    def saved(self, test_domain, db):
        # Depending on ``db`` creates the tables before the aggregates are saved.
        repo = test_domain.repository_for(Swatch)
        red = make_swatch(color=Color.RED, size=Size.SMALL, ref=uuid.uuid4())
        blue = make_swatch(color=Color.BLUE, size=Size.LARGE, ref=uuid.uuid4())
        repo.add(red)
        repo.add(blue)
        return red, blue

    def _ids(self, test_domain, *args, exclude=False, **kwargs):
        query = test_domain.repository_for(Swatch)._dao.query
        query = (
            query.exclude(*args, **kwargs) if exclude else query.filter(*args, **kwargs)
        )
        items = query.all().items
        assert len(items) > 0, "Expected matching aggregates but got none"
        return {item.id for item in items}

    def test_by_member(self, test_domain, saved):
        red, _ = saved

        assert self._ids(test_domain, color=Color.RED) == {red.id}

    def test_by_int_member(self, test_domain, saved):
        _, blue = saved

        assert self._ids(test_domain, size=Size.LARGE) == {blue.id}

    def test_by_stored_value(self, test_domain, saved):
        red, blue = saved

        assert self._ids(test_domain, color="red") == {red.id}
        assert self._ids(test_domain, size=2) == {blue.id}

    def test_by_member_in_a_list(self, test_domain, saved):
        red, _ = saved

        assert self._ids(test_domain, color__in=[Color.RED]) == {red.id}

    def test_by_uuid(self, test_domain, saved):
        red, _ = saved

        assert self._ids(test_domain, ref=red.ref) == {red.id}

    def test_by_uuid_text(self, test_domain, saved):
        red, _ = saved

        assert self._ids(test_domain, ref=str(red.ref)) == {red.id}

    def test_by_uppercase_uuid_text(self, test_domain, saved):
        red, _ = saved

        assert self._ids(test_domain, ref=str(red.ref).upper()) == {red.id}

    def test_by_q_with_a_member(self, test_domain, saved):
        red, _ = saved

        assert self._ids(test_domain, Q(color=Color.RED)) == {red.id}

    def test_exclude_by_q_with_a_uuid(self, test_domain, saved):
        red, blue = saved

        assert self._ids(test_domain, Q(ref=red.ref), exclude=True) == {blue.id}

    def test_by_nested_q(self, test_domain, saved):
        red, blue = saved

        criteria = Q(color=Color.RED) | Q(ref=blue.ref)

        assert self._ids(test_domain, criteria) == {red.id, blue.id}

    def test_the_callers_q_is_unchanged(self, test_domain, saved):
        red, _ = saved
        criteria = Q(color=Color.RED) | Q(ref=red.ref)
        before = str(criteria)

        self._ids(test_domain, criteria)

        assert str(criteria) == before
        assert ("color", Color.RED) in criteria.children
