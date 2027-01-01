import copy
from collections import OrderedDict
from datetime import datetime

import pytest

from protean import Aggregate, Entity, ValueObject
from protean.core.entity import invariant
from protean.exceptions import NotSupportedError, ValidationError
from protean.fields import field, timestamp
from protean.utils import _fully_qualified_name
from protean.utils.reflection import attributes, declared_fields

from .elements import (
    Account,
    AccountWithId,
    Author,
    Comment,
    ConcreteRole,
    Person,
    Post,
    ProfileWithAccountId,
    Role,
    SubclassRole,
)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    # Only `Role`, `Person` and `ConcreteRole` get instantiated in this file.
    # `AccountWithId` and `ProfileWithAccountId` are used for field reflection
    # only, which needs no registration.
    test_domain.register(Role)
    test_domain.register(ConcreteRole)
    test_domain.register(Person)
    test_domain.init(traverse=False)


class TestAggregateStructure:
    def test_that_base_aggregate_cannot_be_instantiated(self):
        with pytest.raises(NotSupportedError) as exc:
            Aggregate()

        assert str(exc.value) == "Aggregate cannot be instantiated"

    def test_aggregate_inheritance(self):
        assert issubclass(Role, Entity)

    def test_successful_aggregate_registration(self, test_domain):
        test_domain.register(Role)
        # `register_elements` already ran `init()`, so this second
        # registration of `Role` needs its own follow-up `init()`.
        test_domain.init(traverse=False)
        assert _fully_qualified_name(Role) in test_domain.registry.aggregates

    def test_field_definitions_declared_in_aggregate(self):
        declared_fields_keys = list(
            OrderedDict(sorted(declared_fields(Role).items())).keys()
        )
        assert declared_fields_keys == ["created_on", "id", "name"]

    def test_declared_reference_fields_in_an_aggregate(self, test_domain):
        declared_fields_keys = list(
            OrderedDict(sorted(declared_fields(Post).items())).keys()
        )
        assert declared_fields_keys == ["author", "comments", "content", "id"]

    def test_declared_has_one_fields_in_an_aggregate(self, test_domain):
        # `author` holds one child entity, so it should be:
        #   absent in attributes
        #   present as `author` in declared_fields
        assert all(
            key in declared_fields(AccountWithId)
            for key in ["author", "email", "id", "password"]
        )
        assert all(
            key in attributes(AccountWithId) for key in ["email", "id", "password"]
        )
        assert "author" not in attributes(AccountWithId)

        # `account` refers to another element, so it should be present as:
        #   `account_id` in attributes
        #   `account` in declared_fields
        assert all(
            key in declared_fields(ProfileWithAccountId)
            for key in ["about_me", "account"]
        )
        assert all(
            key in attributes(ProfileWithAccountId)
            for key in ["about_me", "account_id"]
        )

    def test_declared_child_list_of_an_aggregate(self, test_domain):
        for element in (Post, Comment, Account, Author):
            test_domain.register(element)
        test_domain.init(traverse=False)

        # `comments` holds a list of child entities, so it should be:
        #   absent in attributes
        #   present as `comments` in declared_fields
        assert all(
            key in declared_fields(Post)
            for key in ["comments", "content", "id", "author"]
        )
        assert all(key in attributes(Post) for key in ["content", "id", "author_id"])
        assert "comments" not in attributes(Post)

        # `post` is the link to the parent, so it should be present as:
        #   `post_id` in attributes
        #   `post` in declared_fields
        assert all(
            key in declared_fields(Comment)
            for key in ["added_on", "content", "id", "post"]
        )
        assert all(
            key in attributes(Comment)
            for key in ["added_on", "content", "id", "post_id"]
        )


class TestSubclassedAggregateStructure:
    def test_subclass_aggregate_field_definitions(self):
        declared_fields_keys = list(
            OrderedDict(sorted(declared_fields(SubclassRole).items())).keys()
        )
        assert declared_fields_keys == ["created_on", "id", "name"]

    def test_that_fields_in_base_classes_are_inherited(self):
        declared_fields_keys = list(
            OrderedDict(sorted(declared_fields(ConcreteRole).items())).keys()
        )
        assert declared_fields_keys == ["bar", "foo", "id"]

        role = ConcreteRole(id=3, foo="foo", bar="bar")
        assert role is not None
        assert role.foo == "foo"


class TestAggregateInitialization:
    def test_successful_aggregate_initialization(self):
        role = Role(name="ADMIN")
        assert role is not None
        assert role.name == "ADMIN"
        assert type(role.created_on) is datetime

    def test_individuality(self):
        role1 = Role(name="ADMIN")
        role2 = Role(name="USER")
        assert role1.name == "ADMIN"
        assert role2.name == "USER"

    def test_positional_dict_raises(self):
        with pytest.raises(TypeError) as exc:
            Person({"first_name": "John", "last_name": "Doe", "age": 23})

        assert str(exc.value) == (
            "Person takes keyword arguments only. "
            "Build it from a dict of values as Person(**(template | {...}))."
        )

    def test_initialization_from_merged_dict(self):
        template = {"first_name": "John", "last_name": "Doe", "age": 23}
        person = Person(**(template | {"age": 30}))
        assert person.first_name == "John"
        assert person.last_name == "Doe"
        assert person.age == 30
        assert template == {"first_name": "John", "last_name": "Doe", "age": 23}

    def test_positional_list_raises(self):
        with pytest.raises(TypeError) as exc:
            Person(["John", "Doe", 23])

        assert str(exc.value) == (
            "Person takes keyword arguments only. "
            "Build it from a dict of values as Person(**(template | {...}))."
        )

    def test_error_message_content_on_validation_error(self):
        try:
            Person(last_name="Doe")
        except ValidationError as err:
            assert err.messages == {"first_name": ["is required"]}

        try:
            Person(last_name="Doe", age="old")
        except ValidationError as err:
            assert err.messages == {
                "first_name": ["is required"],
                "age": [
                    "Input should be a valid integer, unable to parse string as an integer"
                ],
            }


class TestAggregateFieldValues:
    def test_that_validation_error_is_raised_if_required_fields_are_not_provided(self):
        with pytest.raises(ValidationError):
            Role(id=123423)

    def test_that_field_values_are_defaulted_when_not_provided(self):
        person = Person(first_name="John", last_name="Doe")
        assert person.age == 21

    def test_that_field_values_with_default_settings_can_be_specified_explicitly(self):
        person = Person(first_name="John", last_name="Doe", age=35)
        assert person.age == 35

    def test_that_validation_error_is_raised_when_specified_string_length_is_breached(
        self,
    ):
        with pytest.raises(ValidationError):
            Role(name="THIS_IS_A_VERY_LONG_ROLE_NAME")

    def test_that_values_are_validated_against_specified_data_types(self):
        with pytest.raises(ValidationError):
            Person(first_name="John", age="Young")


class Addr(ValueObject, part_of="Order"):
    city: str


class Item(Entity, part_of="Order"):
    qty: int | None = None
    code: str | None = field(default=None, init=False)


class Note(Entity, part_of="Order"):
    text: str


class Order(Aggregate):
    name: str
    addr: Addr | None = None
    shipping: Addr | None = None
    items: list[Item] = field(default_factory=list)
    note: Note | None = None


UNDERSCORE_KEY_MESSAGE = "is an internal key, and from_dict does not take it"


class Depot(Aggregate):
    name: str
    addrs: dict[str, Addr] = field(default_factory=dict)
    stops: list[Addr] = field(default_factory=list)
    optional_stops: list[Addr | None] = field(default_factory=list)
    zones: set[Addr] = field(default_factory=set)


class Site(ValueObject, part_of="Branch"):
    city: str

    @invariant.post(code="CITY_UNKNOWN")
    def city_is_known(self):
        if self.city == "nowhere":
            raise ValidationError({"city": ["is unknown"]})


def refuse_x(value):
    if value == "x":
        raise ValidationError("cannot be x", codes=["NAME_IS_X"])


class Branch(Aggregate):
    name: str = field(validators=[refuse_x])
    site: Site


class Crate(Entity, part_of="Guarded"):
    qty: int | None = None


class Guarded(Aggregate):
    name: str
    addr: Addr | None = None
    crates: list[Crate] = field(default_factory=list)

    @invariant.post
    def city_is_not_x(self):
        if self.addr.city == "x":
            raise ValidationError({"addr": ["cannot be x"]})

    @invariant.post
    def has_crates(self):
        if not self.crates:
            raise ValidationError({"_entity": ["needs crates"]})


class Ledger(Aggregate, event_sourced=True):
    name: str


class Signup(Aggregate):
    name: str
    created_at: datetime = timestamp(on="create")
    signup_channel: str = field(max_length=20, frozen=True)
    reference: str | None = field(default=None, init=False)

    @invariant.post
    def name_is_not_x(self):
        if self.name == "x":
            raise ValidationError({"name": ["cannot be x"]})


BAD_INTEGER = "Input should be a valid integer, unable to parse string as an integer"


class TestAggregateFromDict:
    @pytest.fixture(autouse=True)
    def register_from_dict_elements(self, test_domain):
        test_domain.register(Order)
        test_domain.register(Addr)
        test_domain.register(Item)
        test_domain.register(Note)
        test_domain.register(Depot)
        test_domain.register(Branch)
        test_domain.register(Site)
        test_domain.register(Guarded)
        test_domain.register(Crate)
        test_domain.register(Ledger)
        test_domain.register(Signup)
        test_domain.init(traverse=False)

    def test_builds_nested_value_object_and_children(self):
        order = Order.from_dict(
            {"name": "a", "addr": {"city": "Pune"}, "items": [{"qty": 1}]}
        )

        assert isinstance(order, Order)
        assert isinstance(order.addr, Addr)
        assert order.addr.city == "Pune"
        assert isinstance(order.items[0], Item)
        assert order.items[0].qty == 1

    def test_builds_has_one_child_and_several_has_many_children(self):
        order = Order.from_dict(
            {
                "name": "a",
                "note": {"text": "fragile"},
                "items": [{"qty": 1}, {"qty": 2}, {"qty": 3}],
            }
        )

        assert isinstance(order.note, Note)
        assert order.note.text == "fragile"
        assert [item.qty for item in order.items] == [1, 2, 3]
        assert all(item._owner is order for item in order.items)

    def test_builds_annotated_value_object(self):
        order = Order.from_dict({"name": "a", "shipping": {"city": "Pune"}})

        assert isinstance(order.shipping, Addr)
        assert order.shipping.city == "Pune"

    def test_builds_each_value_of_a_dict_of_value_objects(self):
        depot = Depot.from_dict(
            {"name": "a", "addrs": {"home": {"city": "Pune"}, "work": {"city": "Goa"}}}
        )

        assert set(depot.addrs) == {"home", "work"}
        assert all(isinstance(addr, Addr) for addr in depot.addrs.values())
        assert depot.addrs["work"].city == "Goa"

    def test_builds_each_value_of_a_dict_of_value_objects_through_from_dict(self):
        with pytest.raises(ValidationError) as exc:
            Depot.from_dict({"name": "a", "addrs": {"home": {"city": "P", "_x": 1}}})

        assert exc.value.messages == {"_x": [UNDERSCORE_KEY_MESSAGE]}

    @pytest.mark.parametrize("name", ["stops", "optional_stops", "zones"])
    def test_builds_each_item_of_a_collection_of_value_objects_through_from_dict(
        self, name
    ):
        depot = Depot.from_dict({"name": "a", name: [{"city": "Pune"}]})
        assert [addr.city for addr in getattr(depot, name)] == ["Pune"]

        with pytest.raises(ValidationError) as exc:
            Depot.from_dict({"name": "a", name: [{"city": "P", "_x": 1}]})
        assert exc.value.messages == {"_x": [UNDERSCORE_KEY_MESSAGE]}

    @pytest.mark.parametrize("value", [{"city": "c"}, {}])
    def test_reports_the_constructor_error_for_one_dict_on_a_list_field(self, value):
        with pytest.raises(ValidationError) as from_dict_exc:
            Depot.from_dict({"name": "a", "stops": value})
        with pytest.raises(ValidationError) as constructor_exc:
            Depot(name="a", stops=copy.deepcopy(value))

        assert from_dict_exc.value.messages == constructor_exc.value.messages

    def test_keeps_a_child_object_given_in_the_dict(self):
        item = Item(qty=4)

        order = Order.from_dict({"name": "a", "items": [item]})

        assert order.items[0] is item

    def test_rejects_a_value_object_column_name_as_the_constructor_does(self):
        with pytest.raises(ValidationError) as exc:
            Order.from_dict({"name": "a", "addr_city": "Pune"})

        assert exc.value.messages == {"addr_city": ["Pass addr=Addr(...) instead"]}

    def test_fills_auto_identifier_when_absent(self):
        order = Order.from_dict({"name": "a"})

        assert isinstance(order.id, str)
        assert order.id != ""

    def test_keeps_given_identifier(self):
        assert Order.from_dict({"name": "a", "id": "42"}).id == "42"

    def test_fills_auto_identifier_of_event_sourced_aggregate(self):
        ledger = Ledger.from_dict({"name": "a"})

        assert isinstance(ledger.id, str)
        assert ledger.id != ""

    def test_runs_post_invariants(self):
        with pytest.raises(ValidationError) as exc:
            Signup.from_dict({"name": "x", "signup_channel": "web"})

        assert exc.value.messages == {"name": ["cannot be x"]}

    def test_reports_missing_required_field(self):
        with pytest.raises(ValidationError) as exc:
            Order.from_dict({})

        assert exc.value.messages == {"name": ["is required"]}

    def test_reports_undeclared_key(self):
        with pytest.raises(ValidationError) as exc:
            Order.from_dict({"name": "a", "bogus": 1})

        assert list(exc.value.messages) == ["bogus"]

    @pytest.mark.parametrize(
        "data, messages",
        [
            ({"items": [{"qty": "abc"}]}, {"qty": [BAD_INTEGER]}),
            ({"addr": {}}, {"city": ["is required"]}),
            ({"note": {}}, {"note.text": ["is required"]}),
            ({"shipping": {}}, {"city": ["is required"]}),
            ({"addr": "Pune"}, {"addr": ["Input should be an instance of Addr"]}),
        ],
    )
    def test_reports_the_error_of_one_bad_value(self, data, messages):
        with pytest.raises(ValidationError) as exc:
            Order.from_dict({"name": "a", **data})

        assert exc.value.messages == messages

    def test_keys_nested_errors_as_the_constructor_does(self):
        with pytest.raises(ValidationError) as qty_exc:
            Order.from_dict({"name": "a", "items": [{"qty": "abc"}]})
        with pytest.raises(ValidationError) as city_exc:
            Order.from_dict({"name": "a", "addr": {}})

        assert list(qty_exc.value.messages) == ["qty"]
        assert city_exc.value.messages == {"city": ["is required"]}

    def test_reports_every_failure_in_one_error(self):
        with pytest.raises(ValidationError) as exc:
            Order.from_dict({"addr": {}, "items": [{"qty": "abc"}]})

        assert set(exc.value.messages) == {"name", "city", "qty"}
        assert exc.value.messages["name"] == ["is required"]

    def test_leaves_out_the_root_error_on_a_failed_nested_field(self):
        with pytest.raises(ValidationError) as exc:
            Branch.from_dict({"name": "a", "site": {}})

        assert exc.value.messages == {"city": ["is required"]}

    def test_keeps_the_codes_of_nested_and_root_failures(self):
        with pytest.raises(ValidationError) as exc:
            Branch.from_dict({"name": "x", "site": {"city": "nowhere"}})

        assert exc.value.messages == {
            "city": ["is unknown"],
            "name": ["cannot be x"],
        }
        assert exc.value.codes == ["CITY_UNKNOWN", "NAME_IS_X"]

    @pytest.mark.parametrize(
        "data, messages",
        [
            ({"addr": {}}, {"city": ["is required"]}),
            ({"addr": {}, "crates": [{"qty": 1}]}, {"city": ["is required"]}),
            ({"crates": [{"qty": "abc"}]}, {"qty": [BAD_INTEGER]}),
        ],
    )
    def test_runs_no_invariant_when_a_nested_value_fails(self, data, messages):
        with pytest.raises(ValidationError) as exc:
            Guarded.from_dict({"name": "a", **data})

        assert exc.value.messages == messages

    def test_leaves_a_given_child_with_its_owner_when_it_raises(self):
        owner = Order.from_dict({"name": "o", "items": [{"qty": 1}]})
        item = owner.items[0]

        with pytest.raises(ValidationError):
            Order.from_dict({"name": "a", "addr": {}, "items": [item]})

        assert item._owner is owner
        assert owner.items == [item]

    def test_reports_a_message_shared_by_several_items_once(self):
        with pytest.raises(ValidationError) as exc:
            Order.from_dict({"name": "a", "items": [{"qty": "abc"}, {"qty": "xyz"}]})

        assert len(exc.value.messages["qty"]) == 1

    def test_leaves_the_input_unchanged_on_success(self):
        data = {
            "name": "a",
            "addr": {"city": "Pune"},
            "items": [{"qty": 1}],
            "note": {"text": "t"},
        }
        before = copy.deepcopy(data)

        Order.from_dict(data)

        assert data == before

    def test_leaves_the_input_unchanged_on_failure(self):
        data = {"addr": {}, "items": [{"qty": "abc", "_owner": None}], "_version": 3}
        before = copy.deepcopy(data)

        with pytest.raises(ValidationError):
            Order.from_dict(data)

        assert data == before

    def test_refuses_version_key(self):
        with pytest.raises(ValidationError) as exc:
            Order.from_dict({"name": "a", "_version": 3})

        assert exc.value.messages == {
            "_version": ["is an internal key, and from_dict does not take it"]
        }

    def test_refuses_owner_key_in_a_child(self):
        with pytest.raises(ValidationError) as exc:
            Order.from_dict({"name": "a", "items": [{"qty": 1, "_owner": None}]})

        assert list(exc.value.messages) == ["_owner"]

    @pytest.mark.parametrize("data", [[], "name", None])
    def test_refuses_input_that_is_not_a_dict(self, data):
        with pytest.raises(TypeError) as exc:
            Order.from_dict(data)

        assert str(exc.value) == (
            f"Order.from_dict() takes a dict, but received {type(data).__name__}."
        )

    def test_refuses_init_false_key(self):
        with pytest.raises(ValidationError) as exc:
            Signup.from_dict({"name": "a", "signup_channel": "web", "reference": "R-1"})

        assert exc.value.messages == {
            "reference": [
                (
                    "is an `init=False` field, and from_dict does not take it "
                    "without `rebuild=True`"
                )
            ]
        }

    def test_refuses_init_false_key_in_a_child(self):
        with pytest.raises(ValidationError) as exc:
            Order.from_dict({"name": "a", "items": [{"qty": 1, "code": "C"}]})

        assert list(exc.value.messages) == ["code"]

    def test_builds_without_the_init_false_key(self):
        signup = Signup.from_dict({"name": "a", "signup_channel": "web"})

        assert signup.reference is None

    def test_constructor_still_raises_type_error_for_init_false_key(self):
        with pytest.raises(TypeError):
            Signup(name="a", signup_channel="web", reference="R-1")

    def test_fills_create_timestamp(self):
        signup = Signup.from_dict({"name": "a", "signup_channel": "web"})

        assert isinstance(signup.created_at, datetime)
        assert signup.created_at.tzinfo is not None

    def test_sets_frozen_field(self):
        signup = Signup.from_dict({"name": "a", "signup_channel": "web"})

        assert signup.signup_channel == "web"
        with pytest.raises(ValidationError):
            signup.signup_channel = "app"
