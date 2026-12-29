import pytest

from protean import Aggregate, DatabaseModel, Entity, F, UnitOfWork, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import field
from protean.infra.name_translation import query_names
from protean.port.dao import HoldBack
from protean.utils.query import Q


class Address(ValueObject):
    street: str | None = field(max_length=50, default=None)
    city: str | None = field(max_length=50, default=None)
    contains: str | None = field(max_length=50, default=None)


class Shipment(Aggregate):
    name: str | None = field(max_length=50, default=None)
    retries: int = 0
    cap: int = 0
    ship: Address | None = None
    boxes: list["Box"] = field(default_factory=list)


class Box(Entity, part_of=Shipment):
    label: str | None = field(max_length=50, default=None)


class ShipmentModel(DatabaseModel, part_of=Shipment, database_type="memory"):
    name = "full_name"
    cap = "max_retries"
    ship_city = "town"


class Swapped(Aggregate):
    a: str | None = field(max_length=10, default=None)
    b: str | None = field(max_length=10, default=None)


class SwappedModel(DatabaseModel, part_of=Swapped, database_type="memory"):
    a = "b"
    b = "c"


class Wide(Aggregate):
    name: str | None = field(max_length=10, default=None)


class WideModel(DatabaseModel, part_of=Wide, database_type="memory"):
    name = "full__name"


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (
        Shipment,
        Box,
        ShipmentModel,
        Swapped,
        SwappedModel,
        Wide,
        WideModel,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)


@pytest.fixture
def names_of(test_domain):
    return lambda element: test_domain.repository_for(element)._dao.query_names


@pytest.fixture
def names(names_of):
    return names_of(Shipment)


class TestParse:
    @pytest.mark.parametrize(
        ("key", "domain_name", "stored", "lookup"),
        [
            ("name", "name", "full_name", "exact"),
            ("name__in", "name", "full_name", "in"),
            ("ship__city", "ship__city", "town", "exact"),
            ("ship__city__contains", "ship__city", "town", "contains"),
            ("ship__contains", "ship__contains", "ship_contains", "exact"),
            ("ship__contains__contains", "ship__contains", "ship_contains", "contains"),
            ("_version", "_version", "_version", "exact"),
        ],
    )
    def test_a_key_gives_its_domain_name_stored_name_and_lookup(
        self, names, key, domain_name, stored, lookup
    ):
        name, lookup_name = names.parse(key)

        assert (name.key, name.stored, lookup_name) == (domain_name, stored, lookup)

    @pytest.mark.parametrize(
        ("key", "message"),
        [
            (
                "full_name",
                (
                    "`full_name` on `Shipment` is a stored name, and a query takes the "
                    "domain name: `name`"
                ),
            ),
            (
                "town__contains",
                (
                    "`town` on `Shipment` is a stored name, and a query takes the "
                    "domain name: `ship__city`"
                ),
            ),
            (
                "ship_street",
                (
                    "`ship_street` on `Shipment` is a stored name, and a query takes "
                    "the domain name: `ship__street`"
                ),
            ),
            (
                "ship",
                (
                    "`ship` on `Shipment` is a value object, and a query names one of "
                    "its attributes: `ship__street`, `ship__city`, `ship__contains`"
                ),
            ),
            (
                "ship__country",
                (
                    "`ship__country` names no attribute of the value object `ship` on "
                    "`Shipment`. A query names an attribute by one of these paths, with "
                    "at most one lookup after it: `ship__street`, `ship__city`, "
                    "`ship__contains`"
                ),
            ),
            (
                "ship__city__name__exact",
                (
                    "`ship__city__name__exact` names no attribute of the value object "
                    "`ship` on `Shipment`. A query names an attribute by one of these "
                    "paths, with at most one lookup after it: `ship__street`, "
                    "`ship__city`, `ship__contains`"
                ),
            ),
            (
                "boxes",
                (
                    "`boxes` on `Shipment` is an association, and `Shipment` stores no "
                    "value for it. Query the associated entity by its link"
                ),
            ),
            (
                "retries__gte__x",
                (
                    "`retries__gte__x` on `Shipment` has more than one lookup after "
                    "`retries`"
                ),
            ),
            (
                "weight__gt",
                (
                    "`weight` is not a field on `Shipment`. A query can name: "
                    "`_version`, `cap`, `id`, `name`, `retries`, `ship__city`, "
                    "`ship__contains`, `ship__street`"
                ),
            ),
        ],
    )
    def test_any_other_key_raises_and_the_message_gives_the_name(
        self, names, key, message
    ):
        with pytest.raises(KeyError) as err:
            names.parse(key)

        assert err.value.args[0] == message

    @pytest.mark.parametrize(
        ("key", "message"),
        [
            (
                "name__in",
                (
                    "`name__in` on `Shipment` adds a lookup to `name`, and only a "
                    "filter key takes a lookup. Use `name`"
                ),
            ),
            (
                "ship__city__in",
                (
                    "`ship__city__in` on `Shipment` adds a lookup to `ship__city`, and "
                    "only a filter key takes a lookup. Use `ship__city`"
                ),
            ),
            (
                "ship__country",
                (
                    "`ship__country` names no attribute of the value object `ship` on "
                    "`Shipment`. A query names an attribute by one of these paths: "
                    "`ship__street`, `ship__city`, `ship__contains`"
                ),
            ),
        ],
    )
    def test_a_name_outside_a_filter_key_takes_no_lookup(self, names, key, message):
        for resolve in (names.resolve, names.parse_sort_key):
            with pytest.raises(KeyError) as err:
                resolve(key)
            assert err.value.args[0] == message

    def test_a_name_a_model_replaced_is_no_domain_name(self, names):
        with pytest.raises(KeyError) as err:
            names.parse("ship_city")

        assert err.value.args[0] == (
            "`ship_city` on `Shipment` is no domain name, and a query takes the "
            "domain name: `ship__city`"
        )

    def test_a_reference_names_its_link(self, names_of):
        names = names_of(Box)

        assert names.parse("shipment_id")[0].stored == "shipment_id"
        with pytest.raises(KeyError) as err:
            names.parse("shipment")
        assert err.value.args[0] == (
            "`shipment` on `Box` is a reference, and a query names its link: "
            "`shipment_id`"
        )


class TestStoredCriteria:
    def test_a_nested_and_negated_tree_keeps_its_shape(self, names):
        criteria = (Q(name="a") | ~Q(ship__city__contains="Pu")) & Q(retries=1)
        before = repr(criteria)

        stored = names.stored_criteria(criteria)

        expected = (Q(full_name="a") | ~Q(town__contains="Pu")) & Q(retries=1)
        assert stored == expected
        assert repr(criteria) == before

    def test_an_f_target_takes_its_stored_name(self, names):
        stored = names.stored_criteria(
            Q(retries__lt=F("cap")) & Q(name=F("ship__city"))
        )

        (_, cap), (_, city) = stored.children
        assert [key for key, _ in stored.children] == ["retries__lt", "full_name"]
        assert (cap.name, city.name) == ("max_retries", "town")

    def test_an_f_target_refuses_a_stored_name(self, names):
        with pytest.raises(KeyError, match="takes the domain name: `cap`"):
            names.stored_criteria(Q(retries__lt=F("max_retries")))

    @pytest.mark.parametrize("collection", [list, tuple, set, frozenset])
    def test_an_f_inside_a_collection_is_refused(self, test_domain, names, collection):
        criteria = Q(retries__in=collection([F("cap")]))
        message = (
            "The value of `retries__in` is a collection that holds `F('cap')`. An "
            "`F` compares one field with another, so pass it as the whole value of "
            "a lookup such as `gt`."
        )

        with pytest.raises(IncorrectUsageError) as err:
            names.stored_criteria(criteria)
        assert str(err.value) == message

        with pytest.raises(IncorrectUsageError) as err:
            test_domain.repository_for(Shipment).query.filter(criteria).all()
        assert str(err.value) == message

    @pytest.mark.parametrize(
        "value",
        [
            [[F("cap")]],
            [("a", {F("cap")})],
            {"a": F("cap")},
            {"a": {"b": [F("cap")]}},
            [{"a": F("cap")}],
        ],
        ids=["list", "tuple-set", "dict", "dict-dict-list", "list-dict"],
    )
    def test_an_f_at_any_depth_is_refused(self, test_domain, names, value):
        criteria = Q(retries__in=value)
        message = r"`retries__in` is a collection that holds `F\('cap'\)`"

        with pytest.raises(IncorrectUsageError, match=message):
            names.stored_criteria(criteria)
        with pytest.raises(IncorrectUsageError, match=message):
            test_domain.repository_for(Shipment).query.filter(criteria)

    def test_a_nested_collection_with_no_f_is_kept(self, names):
        criteria = Q(retries__in=[[1, {"a": [2]}], {"b": None}])

        (leaf,) = names.stored_criteria(criteria).children
        assert leaf[1] == [[1, {"a": [2]}], {"b": None}]

    def test_a_name_is_translated_once(self, names_of):
        names = names_of(Swapped)

        assert names.stored_criteria(Q(a="1") & Q(b="2")) == Q(b="1") & Q(c="2")
        assert names.stored_sort_keys(["-a", "b"]) == ["-b", "c"]
        assert names.stored_values({"a": 1, "b": 2}) == {"b": 1, "c": 2}

    def test_a_stored_name_with_two_underscores_carries_its_lookup(self, names_of):
        names = names_of(Wide)

        assert names.stored_criteria(Q(name="a")) == Q(full__name__exact="a")
        assert names.stored_criteria(Q(name__in=["a"])) == Q(full__name__in=["a"])

    def test_a_record_with_two_underscores_in_its_stored_name_is_found(
        self, test_domain
    ):
        repo = test_domain.repository_for(Wide)
        repo.add(Wide(id="w1", name="Ann"))
        repo.add(Wide(id="w2", name="Bob"))

        assert [w.id for w in repo.query.filter(name="Ann").all().items] == ["w1"]


def test_a_hold_back_takes_stored_names_and_keeps_lane_of(names):
    def lane_of(row):
        return 0

    stored = names.stored_hold_back(
        HoldBack(
            group_by=("name", "ship__city"),
            applies=Q(name__isnull=False),
            holds=Q(cap=1),
            order=("ship__city", "id"),
            lane_of=lane_of,
            lanes=(Q(name="a"), ~Q(name="a")),
        )
    )

    assert stored.group_by == ("full_name", "town")
    assert stored.applies == Q(full_name__isnull=False)
    assert stored.holds == Q(max_retries=1)
    assert stored.order == ("town", "id")
    assert stored.lanes == (Q(full_name="a"), ~Q(full_name="a"))
    assert stored.lane_of is lane_of


def test_key_of_returns_the_domain_name_of_an_attribute(names):
    assert names.key_of("ship_city") == "ship__city"
    assert names.key_of("name") == "name"


def test_names_are_built_again_after_init(test_domain):
    model_cls = test_domain.repository_for(Shipment)._dao.database_model_cls
    first = query_names(model_cls)
    assert query_names(model_cls) is first

    test_domain.init(traverse=False)

    assert query_names(model_cls) is not first


def test_filter_leaves_the_callers_q_unchanged(test_domain):
    criteria = Q(name="Ann") | Q(ship__city="Pune")
    repo = test_domain.repository_for(Shipment)
    repo.add(Shipment(id="s1", name="Ann"))
    repo.add(Shipment(id="s2", name="Bob"))

    assert [s.id for s in repo.query.filter(criteria).all().items] == ["s1"]
    assert criteria == Q(name="Ann") | Q(ship__city="Pune")


def test_update_all_sets_a_whole_value_object_only_through_its_paths(test_domain):
    dao = test_domain.repository_for(Shipment)._dao
    dao.create(id="s1", ship=Address(street="1 Main", city="Pune"))

    with pytest.raises(KeyError, match="a query names one of its attributes"):
        dao.update_all(Q(id="s1"), {"ship": Address(city="Delhi")})

    dao.update_all(Q(id="s1"), {"ship__city": "Delhi", "ship__street": None})
    assert dao.get("s1").ship == Address(city="Delhi")


def test_a_portable_claim_changes_the_aggregate_the_unit_of_work_holds(test_domain):
    repo = test_domain.repository_for(Shipment)
    repo.add(Shipment(id="s1", name="Ann", ship=Address(street="1 Main", city="Pune")))

    with UnitOfWork():
        loaded = repo.get("s1")
        repo._dao.claim(Q(id="s1"), {"name": "Bob", "ship__city": "Delhi"}, limit=1)

        assert repo.get("s1") is loaded
        assert loaded.name == "Bob"
        assert loaded.ship == Address(street="1 Main", city="Delhi")
