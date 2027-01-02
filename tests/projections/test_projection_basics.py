from enum import StrEnum

import pytest

from protean import Projection, ValueObject
from protean.exceptions import (
    NotSupportedError,
    ValidationError,
)
from protean.fields import field
from protean.utils import _fully_qualified_name
from protean.utils.from_dict import UNDERSCORE_KEY_MESSAGE
from protean.utils.globals import current_domain
from protean.utils.reflection import _FIELDS, _ID_FIELD_NAME


class Person(Projection):
    person_id: str = field(identifier=True, max_length=50)
    first_name: str
    last_name: str | None = None
    age: int = 21


class PersonExplicitID(Projection):
    ssn: str = field(identifier=True, max_length=36)
    first_name: str
    last_name: str | None = None
    age: int = 21


class AbstractPerson(Projection, abstract=True):
    age: int = 5


class BuildingStatus(StrEnum):
    WIP = "WIP"
    DONE = "DONE"


class Building(Projection):
    building_id: str = field(identifier=True, max_length=50)
    name: str | None = field(max_length=50, default=None)
    floors: int | None = None
    status: str | None = None

    @classmethod
    def build(
        cls, building_id: str, name: str, floors: int, status: str | None = None
    ) -> "Building":
        if status is None:
            if floors == 4:
                status = BuildingStatus.DONE.value
            else:
                status = BuildingStatus.WIP.value
        return cls(building_id=building_id, name=name, floors=floors, status=status)


class OrderedPerson(Projection, order_by=("first_name",)):
    person_id: str = field(identifier=True, max_length=50)
    first_name: str
    last_name: str | None = None
    age: int = 21


class PersonWithoutId(Projection):
    first_name: str
    last_name: str | None = None


class AbstractBase(Projection, abstract=True):
    age: int = 0


class ConcreteView(AbstractBase):
    view_id: str = field(identifier=True, max_length=50)
    name: str | None = None


class CachedPerson(Projection, cache="default"):
    person_id: str = field(identifier=True, max_length=50)
    first_name: str


class NoProviderPerson(Projection, database=None, cache=None):
    person_id: str = field(identifier=True, max_length=50)
    first_name: str


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Person)
    test_domain.register(PersonExplicitID)
    test_domain.register(Building)
    test_domain.register(OrderedPerson)
    test_domain.init(traverse=False)


class TestProjectionStructure:
    def test_base_projection_cannot_be_instantiated(self):
        with pytest.raises(NotSupportedError) as exc:
            Projection()
        assert "cannot be instantiated" in str(exc.value)

    def test_projection_has_container_fields(self):
        cf = getattr(Person, _FIELDS, {})
        assert "person_id" in cf
        assert "first_name" in cf
        assert "last_name" in cf
        assert "age" in cf

    def test_projection_tracks_id_field(self):
        assert getattr(Person, _ID_FIELD_NAME) == "person_id"

    def test_explicit_id_field_tracked(self):
        assert getattr(PersonExplicitID, _ID_FIELD_NAME) == "ssn"


class TestProjectionRegistration:
    def test_manual_registration(self, test_domain):
        assert _fully_qualified_name(Person) in test_domain.registry.projections

    def test_a_projection_without_an_identifier_gets_an_added_id(self, test_domain):
        test_domain.register(PersonWithoutId)
        test_domain.init(traverse=False)

        assert getattr(PersonWithoutId, _ID_FIELD_NAME) == "id"
        assert getattr(PersonWithoutId, _FIELDS)["id"].identifier is True

    def test_abstract_flag(self, test_domain):
        assert AbstractPerson.meta_.abstract is True

    def test_abstract_cannot_be_instantiated(self):
        with pytest.raises(NotSupportedError) as exc:
            AbstractPerson(age=30)
        assert "has been marked abstract" in str(exc.value)

    def test_concrete_projection_inheriting_abstract_base_tracks_id(self, test_domain):
        # ``__pydantic_init_subclass__`` skips ``__track_id_field()`` while the
        # inherited ``meta_.abstract`` is True at class creation.
        # ``_derive_element_class`` triggers id tracking again when it clears the flag.
        test_domain.register(ConcreteView)
        test_domain.init(traverse=False)

        assert ConcreteView.meta_.abstract is False
        assert hasattr(ConcreteView, _ID_FIELD_NAME)
        assert getattr(ConcreteView, _ID_FIELD_NAME) == "view_id"

        view = ConcreteView(view_id="V-001", name="Test", age=25)
        assert view.view_id == "V-001"
        assert view.name == "Test"
        assert view.age == 25


class TestProjectionInitialization:
    def test_successful_creation(self):
        person = Person(person_id="123", first_name="John", last_name="Doe")
        assert person.person_id == "123"
        assert person.first_name == "John"
        assert person.last_name == "Doe"
        assert person.age == 21

    def test_default_values(self):
        person = Person(person_id="123", first_name="John")
        assert person.last_name is None
        assert person.age == 21

    def test_positional_dict_raises(self):
        with pytest.raises(TypeError) as exc:
            Person({"person_id": "123", "first_name": "John", "age": 30})
        assert str(exc.value) == (
            "Person takes keyword arguments only. "
            "Build it from a dict of values as Person(**(template | {...}))."
        )

    def test_positional_list_raises(self):
        with pytest.raises(TypeError) as exc:
            Person(["123", "John", "Doe"])
        assert str(exc.value) == (
            "Person takes keyword arguments only. "
            "Build it from a dict of values as Person(**(template | {...}))."
        )

    def test_extra_fields_rejected(self):
        with pytest.raises(ValidationError):
            Person(person_id="123", first_name="John", unknown="bad")

    def test_type_validation(self):
        with pytest.raises(ValidationError):
            Person(person_id="123", first_name="John", age="old")

    def test_missing_required_field_raises(self):
        with pytest.raises(ValidationError) as exc:
            Person(person_id="123")

        assert exc.value.messages == {"first_name": ["is required"]}


class TestProjectionFactory:
    def test_base_projection_has_no_defaults_hook(self):
        assert hasattr(Projection, "defaults") is False

    def test_build_sets_done_for_four_floors(self):
        building = Building.build(building_id="B1", name="Tower", floors=4)
        assert building.status == BuildingStatus.DONE.value

    def test_build_sets_wip_for_other_floor_counts(self):
        building = Building.build(building_id="B2", name="House", floors=1)
        assert building.status == BuildingStatus.WIP.value

    def test_build_keeps_a_given_status(self):
        building = Building.build(
            building_id="B3", name="Tower", floors=4, status=BuildingStatus.WIP.value
        )
        assert building.status == BuildingStatus.WIP.value

    def test_constructor_leaves_status_unset(self):
        building = Building(building_id="B4", name="Tower", floors=4)
        assert building.status is None


class TestProjectionMutation:
    def test_mutate_field(self):
        person = Person(person_id="123", first_name="John")
        person.first_name = "Jane"
        assert person.first_name == "Jane"

    def test_identifier_immutability(self):
        from protean.exceptions import InvalidOperationError

        person = PersonExplicitID(ssn="ABC", first_name="John")
        with pytest.raises(InvalidOperationError):
            person.ssn = "XYZ"

    def test_mutation_type_check(self):
        person = Person(person_id="123", first_name="John")
        with pytest.raises(ValidationError):
            person.age = "not_a_number"


class TestProjectionState:
    def test_new_projection_has_state(self):
        person = Person(person_id="123", first_name="John")
        assert person.state_ is not None
        assert person.state_.is_new is True

    def test_a_saved_projection_is_persisted(self):
        person = Person(person_id="123", first_name="John")
        current_domain.repository_for(type(person)).add(person)
        assert person.state_.is_new is False
        assert person.state_.is_persisted is True

    def test_a_deleted_projection_is_destroyed(self):
        person = Person(person_id="123", first_name="John")
        repository = current_domain.repository_for(Person)
        repository.add(person)

        repository._dao.delete(person)

        assert person.state_.is_destroyed is True

    @pytest.mark.parametrize(
        "name", ["mark_new", "mark_saved", "mark_changed", "mark_destroyed"]
    )
    def test_application_code_cannot_set_a_flag(self, name):
        person = Person(person_id="123", first_name="John")

        with pytest.raises(AttributeError, match=name):
            getattr(person.state_, name)

        assert person.state_.is_new is True
        assert person.state_.is_changed is False
        assert person.state_.is_destroyed is False

    def test_state_setter(self):
        proj = Person(person_id="p-1", first_name="Alice")
        original_state = proj.state_
        proj.state_ = original_state
        assert proj.state_ is original_state


class TestProjectionEquality:
    def test_same_id_equal(self):
        p1 = Person(person_id="123", first_name="John")
        p2 = Person(person_id="123", first_name="Jane")
        assert p1 == p2

    def test_different_id_not_equal(self):
        p1 = Person(person_id="123", first_name="John")
        p2 = Person(person_id="456", first_name="John")
        assert p1 != p2

    def test_different_type_not_equal(self):
        p = Person(person_id="123", first_name="John")
        pe = PersonExplicitID(ssn="123", first_name="John")
        assert p != pe

    def test_hashable(self):
        p1 = Person(person_id="123", first_name="John")
        p2 = Person(person_id="123", first_name="Jane")
        assert hash(p1) == hash(p2)
        s = {p1, p2}
        assert len(s) == 1

    def test_not_equal_to_non_projection(self):
        p = Person(person_id="123", first_name="John")
        assert p != "not a projection"

    def test_eq_without_id_field(self):
        """__eq__ returns False when _ID_FIELD_NAME is missing."""
        p1 = Person(person_id="123", first_name="John")
        p2 = Person(person_id="123", first_name="John")
        saved = getattr(Person, _ID_FIELD_NAME, None)
        try:
            delattr(Person, _ID_FIELD_NAME)
            assert p1 != p2
        finally:
            if saved is not None:
                setattr(Person, _ID_FIELD_NAME, saved)

    def test_hash_without_id_field(self):
        """__hash__ falls back to id(self) when no id field."""
        proj = Person(person_id="123", first_name="John")
        saved = getattr(Person, _ID_FIELD_NAME, None)
        try:
            delattr(Person, _ID_FIELD_NAME)
            assert hash(proj) == id(proj)
        finally:
            if saved is not None:
                setattr(Person, _ID_FIELD_NAME, saved)


class TestProjectionSerialization:
    def test_to_dict(self):
        person = Person(person_id="123", first_name="John", last_name="Doe", age=30)
        data = person.to_dict()
        assert data == {
            "person_id": "123",
            "first_name": "John",
            "last_name": "Doe",
            "age": 30,
        }

    def test_to_dict_with_none(self):
        person = Person(person_id="123", first_name="John")
        data = person.to_dict()
        assert data["last_name"] is None
        assert data["age"] == 21

    def test_to_dict_excludes_private(self):
        person = Person(person_id="123", first_name="John")
        data = person.to_dict()
        assert "_state" not in data

    def test_str_output(self):
        person = Person(person_id="123", first_name="John")
        s = str(person)
        assert "Person object" in s
        assert "person_id" in s

    def test_repr_output(self):
        person = Person(person_id="123", first_name="John")
        r = repr(person)
        assert r.startswith("<Person:")
        assert r.endswith(">")


class TestProjectionMeta:
    def test_default_schema_name(self):
        assert Person.meta_.schema_name == "person"

    def test_default_provider(self):
        assert Person.meta_.database == "default"

    def test_default_order_by(self):
        assert Person.meta_.order_by == ()

    def test_overridden_order_by(self):
        assert OrderedPerson.meta_.order_by == ("first_name",)

    def test_default_limit(self):
        assert Person.meta_.limit == 100

    def test_default_cache(self):
        assert Person.meta_.cache is None

    def test_cache_overrides_provider(self, test_domain):
        test_domain.register(CachedPerson)
        assert CachedPerson.meta_.database is None

    def test_error_without_provider_or_cache(self, test_domain):
        with pytest.raises(NotSupportedError):
            test_domain.register(NoProviderPerson)


class Location(ValueObject):
    city: str


class Profile(Projection):
    profile_id: str = field(identifier=True, max_length=50)
    name: str
    location: Location | None = None


def refuse_nowhere(value):
    if value.city == "nowhere":
        raise ValidationError("is unknown", codes=["CITY_UNKNOWN"])
    if value.city == "offline":
        raise RuntimeError("city lookup failed")


class Card(Projection):
    card_id: str = field(identifier=True, max_length=50)
    name: str
    home: Location = field(validators=[refuse_nowhere])
    work: Location | None = None


class CityCard(Projection):
    """A class whose ``__init__`` takes a city name as the location."""

    card_id: str = field(identifier=True, max_length=50)
    location: Location | None = None

    def __init__(self, **kwargs) -> None:
        if isinstance(kwargs.get("location"), str):
            kwargs["location"] = Location(city=kwargs["location"])
        super().__init__(**kwargs)


class TestProjectionFromDict:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Profile)
        test_domain.register(Card)
        test_domain.register(CityCard)
        test_domain.init(traverse=False)

    def test_builds_projection(self):
        profile = Profile.from_dict({"profile_id": "1", "name": "a"})

        assert isinstance(profile, Profile)
        assert profile.name == "a"

    def test_builds_nested_value_object(self):
        profile = Profile.from_dict(
            {"profile_id": "1", "name": "a", "location": {"city": "Pune"}}
        )

        assert isinstance(profile.location, Location)
        assert profile.location.city == "Pune"

    def test_keys_a_nested_error_by_the_value_object_field(self):
        with pytest.raises(ValidationError) as exc:
            Profile.from_dict({"profile_id": "1", "name": "a", "location": {}})

        assert exc.value.messages == {"city": ["is required"]}

    def test_reports_every_failure_in_one_error(self):
        with pytest.raises(ValidationError) as exc:
            Profile.from_dict({"profile_id": "1", "location": {}})

        assert set(exc.value.messages) == {"name", "city"}

    @pytest.mark.parametrize("data", [[], "name", None])
    def test_refuses_input_that_is_not_a_dict(self, data):
        with pytest.raises(TypeError) as exc:
            Profile.from_dict(data)

        assert str(exc.value) == (
            f"Profile.from_dict() takes a dict, but received {type(data).__name__}."
        )

    def test_reports_a_value_object_type_error_with_a_refused_key(self):
        with pytest.raises(ValidationError) as exc:
            Profile.from_dict({"profile_id": "1", "name": "a", "_x": 1, "location": 42})

        assert exc.value.messages == {
            "_x": [UNDERSCORE_KEY_MESSAGE],
            "location": ["Input should be an instance of Location"],
        }

    @pytest.mark.parametrize("location", [None, {"city": "Pune"}])
    def test_reports_only_the_refused_key_for_a_valid_value_object(self, location):
        with pytest.raises(ValidationError) as exc:
            Profile.from_dict(
                {"profile_id": "1", "name": "a", "_x": 1, "location": location}
            )

        assert exc.value.messages == {"_x": [UNDERSCORE_KEY_MESSAGE]}

    def test_reports_a_value_object_validator_error_with_its_code(self):
        with pytest.raises(ValidationError) as exc:
            Card.from_dict(
                {"card_id": "1", "name": "a", "_x": 1, "home": {"city": "nowhere"}}
            )

        assert exc.value.messages == {
            "_x": [UNDERSCORE_KEY_MESSAGE],
            "home": ["is unknown"],
        }
        assert exc.value.codes == ["CITY_UNKNOWN"]

    def test_reports_the_refused_key_when_a_validator_raises_another_exception(self):
        with pytest.raises(ValidationError) as exc:
            Card.from_dict(
                {
                    "card_id": "1",
                    "name": 1,
                    "_x": 1,
                    "home": {"city": "offline"},
                    "work": 42,
                }
            )

        assert exc.value.messages == {"_x": [UNDERSCORE_KEY_MESSAGE]}

    @pytest.mark.parametrize("rebuild", [False, True])
    def test_refuses_none_in_a_required_value_object(self, rebuild):
        data = {"card_id": "1", "name": "a", "_x": 1, "home": None}

        with pytest.raises(ValidationError) as exc:
            Card.from_dict(data, rebuild=rebuild)

        assert exc.value.messages == {
            "_x": [UNDERSCORE_KEY_MESSAGE],
            "home": ["Input should be an instance of Location"],
        }

    def test_does_not_check_a_value_object_whose_class_is_still_a_name(self):
        class Badge(Projection):
            badge_id: str = field(identifier=True, max_length=50)
            office: "Office"  # noqa: F821

        with pytest.raises(ValidationError) as exc:
            Badge.from_dict({"badge_id": "1", "_x": 1, "office": None})

        assert exc.value.messages == {"_x": [UNDERSCORE_KEY_MESSAGE]}

    def test_does_not_check_a_value_object_of_a_class_with_its_own_init(self):
        data = {"card_id": "1", "location": "Pune"}

        assert CityCard.from_dict(data).location == Location(city="Pune")
        with pytest.raises(ValidationError) as exc:
            CityCard.from_dict({**data, "_x": 1})

        assert exc.value.messages == {"_x": [UNDERSCORE_KEY_MESSAGE]}

    def test_reports_a_value_object_type_error_with_an_absent_identifier(self):
        with pytest.raises(ValidationError) as exc:
            Profile.from_dict({"name": "a", "location": 42}, rebuild=True)

        assert exc.value.messages == {
            "profile_id": ["is required"],
            "location": ["Input should be an instance of Location"],
        }

    def test_reports_what_the_constructor_does_when_it_refuses_no_key(self):
        data = {"profile_id": "1", "name": 1, "location": 42}

        with pytest.raises(ValidationError) as constructor_exc:
            Profile(**data)
        with pytest.raises(ValidationError) as exc:
            Profile.from_dict(data)

        assert exc.value.messages == {
            "name": ["Input should be a valid string"],
            "location": ["Input should be an instance of Location"],
        }
        assert exc.value.messages == constructor_exc.value.messages
