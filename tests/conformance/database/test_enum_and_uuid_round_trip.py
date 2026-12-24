"""Enum and ``uuid.UUID`` fields round-trip and filter on every database adapter."""

import enum
import uuid

import pytest

from protean import Aggregate, Projection, ValueObject
from protean.exceptions import ValidationError
from protean.fields import Identifier, field
from protean.fields import ValueObject as ValueObjectField
from protean.port.dao import HoldBack
from protean.port.database import DatabaseCapabilities
from protean.utils.query import Q


class Color(enum.Enum):
    RED = "red"
    BLUE = "blue"
    GREEN = "green"


class Size(enum.Enum):
    SMALL = 1
    LARGE = 2
    HUGE = 3


PINNED = uuid.UUID("7d9c2f0e-4b1a-4c3e-9f6d-2a8b5e1c0d47")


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
    fit: Size | None = field(default=None, choices=[Size.SMALL, Size.LARGE])
    pinned: uuid.UUID | None = field(default=None, choices=[PINNED])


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


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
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

    def test_a_member_of_declared_choices_loads(self, test_domain):
        repo = test_domain.repository_for(Swatch)
        swatch = make_swatch(fit=Size.LARGE)
        repo.add(swatch)

        assert repo.get(swatch.id).fit is Size.LARGE

    def test_a_uuid_of_declared_choices_loads(self, test_domain):
        repo = test_domain.repository_for(Swatch)
        swatch = make_swatch(pinned=PINNED)
        repo.add(swatch)

        loaded = repo.get(swatch.id)

        assert type(loaded.pinned) is uuid.UUID
        assert loaded.pinned == PINNED

    def test_a_member_outside_the_choices_is_refused(self):
        with pytest.raises(ValidationError) as exc:
            make_swatch(fit=Size.HUGE)

        assert "fit" in exc.value.messages

    def test_a_projection_loads_a_member_and_a_uuid(self, test_domain):
        ref = uuid.uuid4()
        repo = test_domain.repository_for(Palette)
        repo.add(Palette(palette_id="p1", color=Color.RED, ref=ref))

        loaded = repo.get("p1")

        assert loaded.color is Color.RED
        assert type(loaded.ref) is uuid.UUID
        assert loaded.ref == ref


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestFilters:
    @pytest.fixture
    def saved(self, test_domain, db):
        # Depending on ``db`` creates the tables before the aggregates are saved.
        repo = test_domain.repository_for(Swatch)
        red = make_swatch(
            color=Color.RED, size=Size.SMALL, ref=uuid.uuid4(), fit=Size.SMALL
        )
        blue = make_swatch(
            color=Color.BLUE, size=Size.LARGE, ref=uuid.uuid4(), fit=Size.LARGE
        )
        # Matches no filter below, so a filter that drops its condition and
        # returns every row fails.
        green = make_swatch(color=Color.GREEN, size=Size.HUGE, ref=uuid.uuid4())
        for swatch in (red, blue, green):
            repo.add(swatch)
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

    def test_by_member_in_a_set(self, test_domain, saved):
        red, _ = saved

        assert self._ids(test_domain, color__in={Color.RED}) == {red.id}

    def test_by_member_of_declared_choices(self, test_domain, saved):
        _, blue = saved

        assert self._ids(test_domain, fit=Size.LARGE) == {blue.id}

    def test_exclude_by_q_with_a_uuid(self, test_domain, saved):
        red, blue = saved

        ids = self._ids(test_domain, Q(ref=red.ref), exclude=True)

        assert red.id not in ids
        assert blue.id in ids

    def test_by_q_with_uppercase_uuid_text(self, test_domain, saved):
        red, _ = saved

        criteria = Q(ref=str(red.ref).upper())

        assert self._ids(test_domain, criteria) == {red.id}

    def test_by_negated_q_inside_a_q(self, test_domain, saved):
        _, blue = saved

        criteria = Q(~Q(color=Color.RED), size=Size.LARGE)

        assert self._ids(test_domain, criteria) == {blue.id}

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


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
class TestBulkWrites:
    @pytest.fixture
    def saved(self, test_domain, db):
        # Depending on ``db`` creates the tables before the aggregates are saved.
        repo = test_domain.repository_for(Swatch)
        red = make_swatch(color=Color.RED, size=Size.SMALL)
        blue = make_swatch(color=Color.BLUE, size=Size.LARGE)
        repo.add(red)
        repo.add(blue)
        return red, blue

    def test_update_all_writes_a_member_and_a_uuid(self, test_domain, saved):
        red, blue = saved
        ref = uuid.uuid4()
        dao = test_domain.repository_for(Swatch)._dao

        updated = dao.update_all(Q(color=Color.RED), {"color": Color.GREEN, "ref": ref})

        assert updated == 1
        loaded = test_domain.repository_for(Swatch).get(red.id)
        assert loaded.color is Color.GREEN
        assert loaded.ref == ref
        assert test_domain.repository_for(Swatch).get(blue.id).color is Color.BLUE

    def test_count_by_a_member(self, test_domain, saved):
        dao = test_domain.repository_for(Swatch)._dao

        assert dao.count(Q(color=Color.RED)) == 1

    def test_delete_top_by_a_member(self, test_domain, saved):
        _, blue = saved
        dao = test_domain.repository_for(Swatch)._dao

        deleted = dao.delete_top(Q(size=Size.SMALL), limit=5)

        assert deleted == 1
        remaining = dao.query.all().items
        assert [item.id for item in remaining] == [blue.id]

    @pytest.mark.requires_any(
        DatabaseCapabilities.TRANSACTIONS, DatabaseCapabilities.SIMULATED_TRANSACTIONS
    )
    def test_claim_by_a_member_writes_a_member(self, test_domain, saved):
        red, blue = saved
        dao = test_domain.repository_for(Swatch)._dao

        claimed = dao.claim(Q(color=Color.RED), {"color": Color.GREEN}, limit=5)

        assert [item.id for item in claimed] == [red.id]
        assert test_domain.repository_for(Swatch).get(red.id).color is Color.GREEN
        assert test_domain.repository_for(Swatch).get(blue.id).color is Color.BLUE

    @pytest.mark.requires_any(
        DatabaseCapabilities.TRANSACTIONS, DatabaseCapabilities.SIMULATED_TRANSACTIONS
    )
    def test_claim_with_hold_back_by_a_member(self, test_domain, saved):
        red, blue = saved
        dao = test_domain.repository_for(Swatch)._dao
        hold_back = HoldBack(
            group_by=("size",),
            applies=Q(size__isnull=False),
            holds=Q(color__in=["red", "blue", "green"]),
            order=("id",),
            lane_of=lambda row: 0,
        )

        claimed = dao.claim(
            Q(color=Color.RED), {"color": Color.GREEN}, limit=5, hold_back=hold_back
        )

        assert [item.id for item in claimed] == [red.id]
        assert claimed[0].color is Color.GREEN
        assert test_domain.repository_for(Swatch).get(blue.id).color is Color.BLUE

    def test_fetch_by_a_member(self, test_domain, saved):
        red, _ = saved
        dao = test_domain.repository_for(Swatch)._dao

        items = dao.fetch(Q(color=Color.RED) | Q(ref=uuid.UUID(int=0))).items

        assert [item.id for item in items] == [red.id]

    def test_delete_all_by_a_member(self, test_domain, saved):
        _, blue = saved
        dao = test_domain.repository_for(Swatch)._dao

        deleted = dao.delete_all(Q(size=Size.SMALL))

        assert deleted == 1
        remaining = dao.query.all().items
        assert [item.id for item in remaining] == [blue.id]


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
@pytest.mark.parametrize(
    "lookup", ["iexact", "contains", "icontains", "startswith", "endswith"]
)
def test_a_text_lookup_on_a_uuid_field_is_refused(test_domain, lookup):
    query = test_domain.repository_for(Swatch)._dao.query

    with pytest.raises(NotImplementedError, match=f"Lookup `{lookup}` on `ref`"):
        query.filter(**{f"ref__{lookup}": "abc"})
    with pytest.raises(NotImplementedError, match=f"Lookup `{lookup}` on `ref`"):
        query.filter(Q(**{f"ref__{lookup}": "abc"}))


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.FILTER)
def test_a_q_leaf_takes_the_stored_form(test_domain):
    ref = uuid.uuid4()
    query = test_domain.repository_for(Swatch)._dao.query

    stored = query._stored_form_q(
        ~Q(color=Color.RED) | Q(ref=str(ref).upper(), sizes__in=[[Size.LARGE]])
    )

    negated, plain = stored.children
    assert negated.negated is True
    assert negated.children == [("color", "red")]
    assert sorted(plain.children) == [("ref", str(ref)), ("sizes__in", [[2]])]
