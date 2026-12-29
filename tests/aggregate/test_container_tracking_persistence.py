"""An in-place change to a list or dict field is saved, on every entity of an aggregate."""

from types import SimpleNamespace
from typing import Any

import pytest

from protean import Aggregate, Domain, Entity
from protean.fields import field

pytestmark = pytest.mark.no_test_domain


def _build_domain(config: dict[str, Any]) -> SimpleNamespace:
    domain = Domain(name="Container Tracking", config=config)

    class Shelf(Aggregate):
        name: str | None = None
        tags: list[str] = field(default_factory=list)
        attrs: dict[str, Any] | list[Any] = field(default_factory=dict)
        books: list["Book"] = field(default_factory=list)
        sign: "Sign | None" = None

    domain.register(Shelf)

    class Book(Entity, part_of=Shelf):
        title: str | None = None
        tags: list[str] = field(default_factory=list)
        attrs: dict[str, Any] | list[Any] = field(default_factory=dict)

    domain.register(Book)

    class Sign(Entity, part_of=Shelf):
        text: str | None = None
        tags: list[str] = field(default_factory=list)
        attrs: dict[str, Any] | list[Any] = field(default_factory=dict)

    domain.register(Sign)

    class Profile(Aggregate):
        prefs: dict[str, Any] = field(default_factory=dict)

    domain.register(Profile)

    domain.init(traverse=False)
    return SimpleNamespace(
        domain=domain, Shelf=Shelf, Book=Book, Sign=Sign, Profile=Profile
    )


@pytest.fixture(
    params=[
        pytest.param({"provider": "memory"}, id="memory"),
        pytest.param("sqlite", id="sqlite", marks=pytest.mark.sqlite),
    ]
)
def app(request, tmp_path):
    database = request.param
    if database == "sqlite":
        database = {
            "provider": "sqlite",
            "database_uri": f"sqlite:///{tmp_path / 'tracking.db'}",
        }
    app = _build_domain({"databases": {"default": database}})
    with app.domain.domain_context():
        app.domain.setup_database()
        yield app
        app.domain.drop_database()
    app.domain.close()


def _stored_shelf(app):
    shelf = app.Shelf(
        name="s",
        tags=["a"],
        attrs={"k": 1, "n": {"m": 1}},
        books=[app.Book(title="b", tags=["a"], attrs={"k": 1, "n": {"m": 1}})],
        sign=app.Sign(text="t", tags=["a"], attrs={"k": 1, "n": {"m": 1}}),
    )
    repo = app.domain.repository_for(app.Shelf)
    repo.add(shelf)
    return repo, repo.get(shelf.id)


_ENTITIES = {
    "aggregate": lambda shelf: shelf,
    "has_many_child": lambda shelf: shelf.books[0],
    "has_one_child": lambda shelf: shelf.sign,
}


class TestChangeInPlaceIsSaved:
    @pytest.mark.parametrize("where", list(_ENTITIES))
    def test_list_append_is_saved(self, app, where):
        repo, shelf = _stored_shelf(app)
        _ENTITIES[where](shelf).tags.append("b")
        repo.add(shelf)

        assert _ENTITIES[where](repo.get(shelf.id)).tags == ["a", "b"]

    @pytest.mark.parametrize("where", list(_ENTITIES))
    def test_dict_item_assignment_is_saved(self, app, where):
        repo, shelf = _stored_shelf(app)
        _ENTITIES[where](shelf).attrs["j"] = 2
        repo.add(shelf)

        assert _ENTITIES[where](repo.get(shelf.id)).attrs == {
            "k": 1,
            "n": {"m": 1},
            "j": 2,
        }

    @pytest.mark.parametrize("where", list(_ENTITIES))
    def test_nested_dict_item_assignment_is_saved(self, app, where):
        repo, shelf = _stored_shelf(app)
        _ENTITIES[where](shelf).attrs["n"]["m"] = 2
        repo.add(shelf)

        assert _ENTITIES[where](repo.get(shelf.id)).attrs == {"k": 1, "n": {"m": 2}}

    @pytest.mark.parametrize(
        "change",
        [
            pytest.param(
                lambda prefs: prefs["email"].__setitem__("daily", True), id="dict"
            ),
            pytest.param(
                lambda prefs: prefs["tags"][0].__setitem__("k", 2), id="list_of_dicts"
            ),
        ],
    )
    def test_nested_change_is_saved(self, app, change):
        repo = app.domain.repository_for(app.Profile)
        profile = app.Profile(prefs={"email": {"daily": False}, "tags": [{"k": 1}]})
        repo.add(profile)
        loaded = repo.get(profile.id)

        change(loaded.prefs)
        expected = {"email": {"daily": False}, "tags": [{"k": 1}]}
        change(expected)
        repo.add(loaded)

        assert repo.get(profile.id).prefs == expected
        assert repo.get(profile.id).prefs != {
            "email": {"daily": False},
            "tags": [{"k": 1}],
        }


class TestUnchangedEntity:
    def test_saving_an_unchanged_loaded_aggregate_keeps_its_version(self, app):
        repo, shelf = _stored_shelf(app)
        version = shelf._version

        assert shelf.state_.is_changed is False
        repo.add(shelf)

        assert repo.get(shelf.id)._version == version
