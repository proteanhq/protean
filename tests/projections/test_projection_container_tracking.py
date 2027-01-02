"""An in-place change to a projection's list, dict or set field is an assignment to the field."""

import copy
import pickle
from datetime import datetime
from enum import Enum
from typing import Any

import pytest
from pydantic import field_validator
from pydantic_core import core_schema

from protean import Domain, Projection
from protean._deprecation import RemovedInProtean021Warning
from protean.exceptions import ValidationError
from protean.fields import auto, field
from protean.utils.globals import current_domain
from tests.shared import provider_adapter


class PersonView(Projection):
    person_id: str = auto(identifier=True)
    tags: list[str] = field(default_factory=list)
    prefs: dict[str, Any] = field(default_factory=dict)
    marks: set[str] = field(default_factory=set)


class CappedView(Projection):
    person_id: str = auto(identifier=True)
    tags: list[str] = field(default_factory=list, max_length=2)


class FrozenView(Projection):
    person_id: str = auto(identifier=True)
    tags: list[str] = field(default_factory=list, frozen=True)
    prefs: dict[str, Any] = field(default_factory=dict, frozen=True)
    marks: set[str] = field(default_factory=set, frozen=True)


class Colour(Enum):
    RED = "red"


CHECKED: list[list[str]] = []


def _refuse_x(tags: list[str]) -> None:
    CHECKED.append(list(tags))
    if "x" in tags:
        raise ValueError("x is not allowed")


class ValidatedView(Projection):
    person_id: str = auto(identifier=True)
    tags: list[str] = field(default_factory=list, validators=[_refuse_x])
    colours: list[Colour] = field(default_factory=list)


with pytest.warns(RemovedInProtean021Warning):

    class MeddledView(Projection):
        """Its validator changes another field before it refuses a value."""

        person_id: str = auto(identifier=True)
        tags: list[str] = field(default_factory=list)
        name: str = field(default="old")

        @field_validator("name")
        @classmethod
        def refuses_after_a_change(cls, value, info):
            if value == "bad":
                info.data["tags"].append("t")
                raise ValueError("bad is not allowed")
            return value


class LateRefusalView(Projection):
    """Its schema refuses a value after Pydantic wrote it."""

    person_id: str = auto(identifier=True)
    name: str = field(default="old")

    @classmethod
    def __get_pydantic_core_schema__(cls, source, handler):
        def refuse_bad(view):
            if view.name == "bad":
                raise ValueError("bad is not allowed")
            return view

        return core_schema.no_info_after_validator_function(refuse_bad, handler(source))


@pytest.fixture(
    params=[
        pytest.param("memory"),
        pytest.param("sqlite", marks=pytest.mark.sqlite),
    ]
)
def views(request, tmp_path):
    """Return the ``PersonView`` repository of a domain on the memory provider or on SQLite."""
    config: dict[str, Any] = {"provider": "memory"}
    if request.param == "sqlite":
        config = {
            "provider": "sqlite",
            "database_uri": f"sqlite:///{tmp_path / 'views.db'}",
        }
    domain = Domain(name="Views", config={"databases": {"default": config}})
    domain.register(PersonView)
    domain.init(traverse=False)
    with domain.domain_context():
        repository = domain.repository_for(PersonView)
        assert repository._dao  # Builds the table definition.
        if request.param == "sqlite":
            provider_adapter(domain).create_schema()
        yield repository
    domain.close()


@pytest.fixture
def registered(test_domain):
    for element in (
        PersonView,
        CappedView,
        FrozenView,
        ValidatedView,
        MeddledView,
        LateRefusalView,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)


def _loaded(cls=PersonView, **values):
    """Build ``cls`` and return it in the state of a projection loaded from a store."""
    view = cls(person_id="1", **values)
    current_domain.repository_for(type(view)).add(view)
    return view


def _set_nested(view):
    view.prefs["email"]["daily"] = True


_CHANGES = [
    pytest.param(
        lambda view: view.tags.append("b"), "tags", ["a", "b"], id="list-append"
    ),
    pytest.param(
        lambda view: view.prefs.update(sms=True),
        "prefs",
        {"email": {"daily": False}, "sms": True},
        id="dict-update",
    ),
    pytest.param(_set_nested, "prefs", {"email": {"daily": True}}, id="nested-dict"),
    pytest.param(lambda view: view.marks.add("b"), "marks", {"a", "b"}, id="set-add"),
]


class TestSavedChange:
    @pytest.fixture(autouse=True)
    def stored(self, views):
        views.add(
            PersonView(
                person_id="1",
                tags=["a"],
                prefs={"email": {"daily": False}},
                marks={"a"},
            )
        )

    @pytest.mark.parametrize(("change", "name", "expected"), _CHANGES)
    def test_a_change_to_a_loaded_projection(self, views, change, name, expected):
        view = views.get("1")
        assert view.state_.is_changed is False

        change(view)
        views.add(view)

        assert getattr(views.get("1"), name) == expected

    @pytest.mark.parametrize(("change", "name", "expected"), _CHANGES)
    def test_a_change_to_a_projection_read_through_a_query(
        self, views, change, name, expected
    ):
        view = views.query.filter(person_id="1").all().first
        assert view.state_.is_changed is False

        change(view)
        assert view.state_.is_changed is True
        views.add(view)

        assert getattr(views.get("1"), name) == expected


@pytest.mark.usefixtures("registered")
class TestChecks:
    def test_max_length_refuses_the_change(self):
        view = _loaded(CappedView, tags=["a", "b"])

        with pytest.raises(ValidationError) as exc:
            view.tags.append("c")

        assert list(exc.value.messages) == ["tags"]
        assert view.tags == ["a", "b"]
        assert view.state_.is_changed is False

    def test_frozen_field_refuses_the_change(self):
        view = _loaded(FrozenView, tags=["a"])

        with pytest.raises(ValidationError) as exc:
            view.tags.append("b")
        with pytest.raises(ValidationError):
            view.tags += ["b"]

        assert exc.value.messages == {"tags": ["is frozen and cannot be changed"]}
        assert view.tags == ["a"]
        assert view.state_.is_changed is False

    @pytest.mark.parametrize("item", ["a", "b"])
    def test_frozen_set_refuses_the_change(self, item):
        view = _loaded(FrozenView, marks={"a"})

        with pytest.raises(ValidationError) as exc:
            view.marks.add(item)

        assert exc.value.messages == {"marks": ["is frozen and cannot be changed"]}
        assert view.marks == {"a"}
        assert view.state_.is_changed is False

    def test_a_set_in_a_dict_is_refused_and_named_as_a_set(self):
        view = _loaded(marks={"a"})

        with pytest.raises(ValidationError) as exc:
            view.prefs = {"k": view.marks}

        assert exc.value.messages == {
            "prefs": ["Value at 'k' is of type set, which is not a JSON type"]
        }

    def test_setdefault_with_a_key_the_dict_holds_is_no_change(self):
        view = _loaded(FrozenView, prefs={"sms": True})

        assert view.prefs.setdefault("sms", False) is True
        assert view.state_.is_changed is False

        with pytest.raises(ValidationError):
            view.prefs.setdefault("email", True)
        assert view.prefs == {"sms": True}

    @pytest.mark.parametrize(
        ("change", "path"),
        [
            pytest.param(lambda view, at: view.prefs.update(at=at), "at", id="outer"),
            pytest.param(
                lambda view, at: view.prefs["email"].update(at=at),
                "email.at",
                id="nested",
            ),
        ],
    )
    def test_a_value_json_cannot_hold_is_refused(self, change, path):
        view = _loaded(prefs={"email": {"daily": False}})

        with pytest.raises(ValidationError) as exc:
            change(view, datetime(2026, 1, 1))

        assert exc.value.messages == {
            "prefs": [
                f"Value at '{path}' is of type datetime, which is not a JSON type"
            ]
        }
        assert view.prefs == {"email": {"daily": False}}
        assert view.state_.is_changed is False

    def test_a_validator_refuses_the_change(self):
        view = _loaded(ValidatedView, tags=["a"])

        with pytest.raises(ValidationError) as exc:
            view.tags.append("x")

        assert exc.value.messages == {"tags": ["x is not allowed"]}
        assert view.tags == ["a"]
        assert view.state_.is_changed is False

    def test_the_choices_of_an_enum_refuse_the_change(self):
        view = _loaded(ValidatedView, colours=[Colour.RED])

        with pytest.raises(ValidationError):
            view.colours.append("green")

        assert view.colours == [Colour.RED]
        assert view.state_.is_changed is False

    def test_a_refused_assignment_leaves_the_projection_unchanged(self, test_domain):
        repository = test_domain.repository_for(MeddledView)
        repository.add(MeddledView(person_id="1"))
        view = repository.get("1")

        with pytest.raises(ValidationError) as exc:
            view.name = "bad"

        assert exc.value.messages == {"name": ["bad is not allowed"]}
        assert view.name == "old"
        assert view.state_.is_changed is False
        repository.add(view)
        assert repository.get("1").tags == []

    def test_a_value_refused_after_the_write_does_not_stay(self):
        view = _loaded(LateRefusalView)
        before = set(view.model_fields_set)

        with pytest.raises(ValidationError):
            view.name = "bad"

        assert view.name == "old"
        assert view.model_fields_set == before
        assert view.state_.is_changed is False

    def test_augmented_assignment_runs_the_checks_once(self):
        view = _loaded(ValidatedView, tags=["a"])
        CHECKED.clear()

        view.tags += ["b"]

        assert CHECKED == [["a", "b"]]

    def test_assigning_a_field_its_own_value_runs_the_checks(self):
        view = _loaded(ValidatedView, tags=["a"])
        view.tags += ["b"]
        CHECKED.clear()

        view.tags = view.tags

        assert CHECKED == [["a", "b"]]

    def test_augmented_assignment_whose_operand_assigns_the_field(self):
        view = _loaded(tags=["a"])

        def items():
            view.tags = ["b"]
            return ["c"]

        view.tags += items()

        # The statement read the old list first, and stores that list.
        assert view.tags == ["a", "c"]
        assert view.state_.is_changed is True

    def test_augmented_assignment_keeps_the_container(self):
        view = _loaded(tags=["a"], prefs={"a": 1}, marks={"a"})
        held = (view.tags, view.prefs, view.marks)

        view.tags += ["b"]
        view.prefs |= {"b": 2}
        view.marks |= {"b"}

        assert view.tags is held[0] and view.tags == ["a", "b"]
        assert view.prefs is held[1] and view.prefs == {"a": 1, "b": 2}
        assert view.marks is held[2] and view.marks == {"a", "b"}
        assert view.state_.is_changed is True

    def test_building_a_projection_does_not_mark_it_changed(self):
        view = PersonView(person_id="1", tags=["a"], marks={"a"})

        assert view.state_.is_changed is False

    def test_the_old_list_is_detached_after_an_assignment(self):
        view = _loaded(tags=["a"])
        old = view.tags

        view.tags = ["b"]
        current_domain.repository_for(type(view)).add(view)
        old.append("c")

        assert view.tags == ["b"]
        assert view.state_.is_changed is False


@pytest.mark.usefixtures("registered")
class TestCopies:
    @pytest.mark.parametrize(
        "copied",
        [
            pytest.param(copy.copy, id="copy"),
            pytest.param(copy.deepcopy, id="deepcopy"),
            pytest.param(lambda view: view.model_copy(), id="model_copy"),
            pytest.param(lambda view: view.model_copy(deep=True), id="model_copy_deep"),
            pytest.param(lambda view: pickle.loads(pickle.dumps(view)), id="pickle"),
        ],
    )
    def test_a_copy_holds_its_own_values(self, copied):
        first = _loaded(tags=["a"], prefs={"email": {"daily": False}}, marks={"a"})

        second = copied(first)
        second.tags.append("b")
        second.prefs["email"]["daily"] = True
        second.marks.add("b")

        assert second.tags == ["a", "b"]
        assert second.prefs == {"email": {"daily": True}}
        assert second.marks == {"a", "b"}
        assert second.state_.is_changed is True
        assert first.tags == ["a"]
        assert first.prefs == {"email": {"daily": False}}
        assert first.marks == {"a"}
        assert first.state_.is_changed is False

    @pytest.mark.parametrize(
        "copied", [copy.copy, lambda view: view.model_copy()], ids=["copy", "model"]
    )
    def test_a_save_of_the_copy_leaves_the_change_of_the_source_pending(
        self, test_domain, copied
    ):
        views = test_domain.repository_for(PersonView)
        views.add(PersonView(person_id="1", tags=["a"]))
        first = views.get("1")
        second = copied(first)
        first.tags.append("source")
        second.tags.append("copy")

        views.add(second)
        assert first.state_.is_changed is True
        views.add(first)

        assert views.get("1").tags == ["a", "source"]

    def test_model_copy_with_an_update_tracks_the_new_value(self):
        second = _loaded(tags=["a"]).model_copy(update={"tags": ["b"]})
        current_domain.repository_for(type(second)).add(second)

        second.tags.append("c")

        assert second.tags == ["b", "c"]
        assert second.state_.is_changed is True
