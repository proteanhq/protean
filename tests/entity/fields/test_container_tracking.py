"""An in-place change to a list or dict field is an assignment to the field."""

import copy
import json
import pickle
from datetime import datetime
from typing import Any

import pytest

from protean import Aggregate, Entity
from protean.core.aggregate import atomic_change
from protean.core.entity import invariant
from protean.exceptions import ValidationError
from protean.fields import field
from protean.utils.globals import current_domain


class Post(Aggregate):
    tags: list[str] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)
    words: list[str] = field(default_factory=list)
    attrs: dict[str, Any] | list[Any] = field(default_factory=dict)


class Capped(Aggregate):
    tags: list[str] = field(default_factory=list, max_length=2)


class Frozen(Aggregate):
    tags: list[str] = field(default_factory=list, frozen=True)


class Guarded(Aggregate):
    tags: list[str] = field(default_factory=list)

    @invariant.post
    def refuses_x(self):
        if "x" in self.tags:
            raise ValidationError({"tags": ["x is not allowed"]})


class PreGuarded(Aggregate):
    tags: list[str] = field(default_factory=list)

    @invariant.pre
    def locked_after_x(self):
        if "x" in self.tags:
            raise ValidationError({"tags": ["locked"]})


class GuardedMeta(Aggregate):
    meta: dict[str, Any] = field(default_factory=dict)

    @invariant.post
    def refuses_x(self):
        if self.meta.get("e", {}).get("d") == "x":
            raise ValidationError({"meta": ["x is not allowed"]})


class Shelf(Aggregate):
    books: list["Book"] = field(default_factory=list)

    @invariant.post
    def refuses_x(self):
        if any("x" in book.tags for book in self.books):
            raise ValidationError({"tags": ["x is not allowed"]})


class Book(Entity, part_of=Shelf):
    tags: list[str] = field(default_factory=list)


@pytest.fixture(autouse=True)
def register(test_domain):
    for element in (Post, Capped, Frozen, Guarded, PreGuarded, GuardedMeta, Shelf):
        test_domain.register(element)
    test_domain.register(Book)
    test_domain.init(traverse=False)


def _loaded(cls, **values):
    """Build ``cls`` and return it after saving it through its repository."""
    entity = cls(**values)
    current_domain.repository_for(type(entity)).add(entity)
    return entity


_LIST_CHANGES = {
    "append": lambda c: c.append("z"),
    "extend": lambda c: c.extend(iter(["y", "z"])),
    "insert": lambda c: c.insert(0, "z"),
    "remove": lambda c: c.remove("b"),
    "pop": lambda c: c.pop(),
    "pop_index": lambda c: c.pop(0),
    "clear": lambda c: c.clear(),
    "sort": lambda c: c.sort(reverse=True),
    "sort_key": lambda c: c.sort(key=lambda item: -ord(item)),
    "reverse": lambda c: c.reverse(),
    "iadd": lambda c: c.__iadd__(["z"]),
    "imul": lambda c: c.__imul__(2),
    "set_index": lambda c: c.__setitem__(0, "z"),
    "set_slice": lambda c: c.__setitem__(slice(0, 1), ["y", "z"]),
    "del_index": lambda c: c.__delitem__(0),
    "del_slice": lambda c: c.__delitem__(slice(0, 2)),
}

_DICT_CHANGES = {
    "set_key": lambda c: c.__setitem__("z", 3),
    "del_key": lambda c: c.__delitem__("a"),
    "update": lambda c: c.update({"z": 3}, y=4),
    "setdefault": lambda c: c.setdefault("z", 3),
    "pop": lambda c: c.pop("a"),
    "popitem": lambda c: c.popitem(),
    "clear": lambda c: c.clear(),
    "ior": lambda c: c.__ior__({"z": 3}),
}


class TestEveryChangingMethodIsTracked:
    @pytest.mark.parametrize("change", _LIST_CHANGES.values(), ids=_LIST_CHANGES)
    def test_list_method(self, change):
        post = _loaded(Post, tags=["a", "b", "c"])
        expected = ["a", "b", "c"]

        assert change(post.tags) == change(expected)
        assert post.state_.is_changed is True
        assert post.tags == expected
        assert expected != ["a", "b", "c"]

    @pytest.mark.parametrize("change", _DICT_CHANGES.values(), ids=_DICT_CHANGES)
    def test_dict_method(self, change):
        post = _loaded(Post, meta={"a": 1, "b": 2})
        expected = {"a": 1, "b": 2}

        assert change(post.meta) == change(expected)
        assert post.state_.is_changed is True
        assert post.meta == expected
        assert expected != {"a": 1, "b": 2}

    def test_augmented_assignment_keeps_the_container(self):
        post = _loaded(Post, tags=["a"], meta={"a": 1})
        tags, meta = post.tags, post.meta

        post.tags += ["b"]
        post.meta |= {"b": 2}

        assert post.tags is tags and post.meta is meta
        assert post.tags == ["a", "b"] and post.meta == {"a": 1, "b": 2}

    def test_field_declared_with_list_and_dict(self):
        post = _loaded(Post, words=["a"], attrs={"a": 1})

        post.words.append("b")
        post.attrs["b"] = 2

        assert post.state_.is_changed is True
        assert post.words == ["a", "b"] and post.attrs == {"a": 1, "b": 2}

    def test_a_held_reference_stays_live(self):
        post = _loaded(Post, tags=["a"])
        tags = post.tags

        tags.append("b")
        tags.append("c")

        assert post.tags is tags
        assert post.tags == ["a", "b", "c"]
        assert post.state_.is_changed is True

    def test_setdefault_returns_the_tracked_value(self):
        post = _loaded(Post, meta={})

        post.meta.setdefault("seen", []).append("a")

        assert post.meta == {"seen": ["a"]}
        assert post.state_.is_changed is True


class TestNestedContainers:
    def test_change_inside_a_nested_dict_marks_the_entity_changed(self):
        post = _loaded(Post, meta={"email": {"daily": False}})

        post.meta["email"]["daily"] = True

        assert post.state_.is_changed is True
        assert post.meta == {"email": {"daily": True}}

    def test_change_inside_a_dict_in_a_list(self):
        post = _loaded(Post, meta={"tags": [{"k": 1}]})
        item = post.meta["tags"][0]

        item["k"] = 2

        assert post.state_.is_changed is True
        assert post.meta == {"tags": [{"k": 2}]}
        assert post.meta["tags"][0] is item

    def test_a_nested_container_follows_its_item_after_an_insert(self):
        post = _loaded(Post, meta={"tags": [{"k": 1}]})
        item = post.meta["tags"][0]

        post.meta["tags"].insert(0, {"k": 0})
        current_domain.repository_for(type(post)).add(post)
        item["k"] = 2

        assert post.state_.is_changed is True

        assert post.meta == {"tags": [{"k": 0}, {"k": 2}]}

    @pytest.mark.parametrize(
        "change",
        [
            pytest.param(lambda meta: meta.__setitem__("n", meta["n"]), id="same"),
            pytest.param(lambda meta: meta.update({"n": meta["n"]}), id="update"),
            pytest.param(lambda meta: meta["n"].__ior__({"z": 1}), id="ior"),
        ],
    )
    def test_putting_a_nested_dict_back_keeps_it_live(self, change):
        post = _loaded(Post, meta={"n": {"x": 1}})
        held = post.meta["n"]

        change(post.meta)
        held["w"] = 2

        assert post.meta["n"] is held
        assert post.meta["n"]["w"] == 2

    def test_augmented_assignment_on_a_nested_value_keeps_it_live(self):
        post = _loaded(Post, meta={"n": {"x": 1}, "l": [1]})
        held_dict, held_list = post.meta["n"], post.meta["l"]

        post.meta["n"] |= {"z": 1}
        post.meta["l"] += [2]
        held_dict["w"] = 2
        held_list.append(3)

        assert post.meta == {"n": {"x": 1, "z": 1, "w": 2}, "l": [1, 2, 3]}
        assert post.state_.is_changed is True

    def test_pop_returns_the_nested_container_and_detaches_it(self):
        post = _loaded(Post, meta={"l": [{"k": 1}]})
        held = post.meta["l"][0]

        popped = post.meta["l"].pop(0)
        current_domain.repository_for(type(post)).add(post)
        popped["k"] = 2

        assert popped is held
        assert post.meta == {"l": []}
        assert post.state_.is_changed is False

    def test_a_replaced_nested_container_is_detached(self):
        post = _loaded(Post, meta={"email": {"daily": False}})
        old = post.meta["email"]

        post.meta["email"] = {"weekly": True}
        current_domain.repository_for(type(post)).add(post)
        old["daily"] = True

        assert post.meta == {"email": {"weekly": True}}
        assert post.state_.is_changed is False


class TestFailedChange:
    def test_max_length_refuses_the_change(self):
        capped = _loaded(Capped, tags=["a", "b"])

        with pytest.raises(ValidationError) as exc:
            capped.tags.append("c")

        assert "tags" in exc.value.messages
        assert capped.tags == ["a", "b"]
        assert capped.state_.is_changed is False

    def test_post_invariant_refuses_the_change(self):
        guarded = _loaded(Guarded, tags=["a"])
        tags = guarded.tags

        with pytest.raises(ValidationError) as exc:
            guarded.tags.append("x")

        assert exc.value.messages == {"tags": ["x is not allowed"]}
        assert guarded.tags == ["a"]
        assert guarded.tags is tags
        assert guarded.state_.is_changed is False

    @pytest.mark.parametrize(
        "change",
        [
            pytest.param(lambda c: c.insert(0, "x"), id="insert"),
            pytest.param(lambda c: c.extend(["x"]), id="extend"),
            pytest.param(lambda c: c.__iadd__(["x"]), id="iadd"),
            pytest.param(lambda c: c.__setitem__(0, "x"), id="set_index"),
            pytest.param(lambda c: c.__setitem__(slice(0, 1), ["x"]), id="set_slice"),
        ],
    )
    def test_every_method_refused_by_an_invariant_changes_nothing(self, change):
        guarded = _loaded(Guarded, tags=["a"])
        tags = guarded.tags

        with pytest.raises(ValidationError):
            change(guarded.tags)

        assert guarded.tags == ["a"]
        assert guarded.tags is tags
        assert guarded.state_.is_changed is False

    def test_a_refused_nested_change_changes_nothing(self):
        guarded = _loaded(GuardedMeta, meta={"e": {"d": "a"}})
        held = guarded.meta["e"]

        with pytest.raises(ValidationError) as exc:
            guarded.meta["e"]["d"] = "x"

        assert exc.value.messages == {"meta": ["x is not allowed"]}
        assert guarded.meta == {"e": {"d": "a"}}
        assert guarded.meta["e"] is held
        assert guarded.state_.is_changed is False

    def test_a_refused_change_on_a_child_changes_nothing(self):
        shelf = Shelf(books=[Book(tags=["a"])])
        current_domain.repository_for(Shelf).add(shelf)
        book = shelf.books[0]

        with pytest.raises(ValidationError) as exc:
            book.tags.append("x")

        assert exc.value.messages == {"tags": ["x is not allowed"]}
        assert book.tags == ["a"]
        assert book.state_.is_changed is False

    def test_augmented_assignment_checks_the_change_once(self):
        guarded = _loaded(PreGuarded, tags=["a"])
        tags = guarded.tags

        guarded.tags += ["x"]

        assert guarded.tags == ["a", "x"]
        assert guarded.tags is tags
        assert guarded.state_.is_changed is True

    def test_assigning_the_field_its_own_list_runs_the_checks(self):
        guarded = _loaded(PreGuarded, tags=["x"])

        with pytest.raises(ValidationError) as exc:
            guarded.tags = guarded.tags

        assert exc.value.messages == {"tags": ["locked"]}
        assert guarded.state_.is_changed is False

    def test_self_assignment_after_augmenting_a_local_alias_runs_the_checks(self):
        guarded = _loaded(PreGuarded, tags=["a"])
        held = guarded.tags
        held += ["x"]

        with pytest.raises(ValidationError) as exc:
            guarded.tags = guarded.tags

        assert exc.value.messages == {"tags": ["locked"]}

    def test_self_assignment_after_a_direct_iadd_call_runs_the_checks(self):
        guarded = _loaded(PreGuarded, tags=["a"])
        guarded.tags.__iadd__(["x"])

        with pytest.raises(ValidationError) as exc:
            guarded.tags = guarded.tags

        assert exc.value.messages == {"tags": ["locked"]}

    def test_setting_an_item_to_itself_is_a_change(self):
        post = _loaded(Post, tags=["a"])

        post.tags[0] = post.tags[0]

        assert post.state_.is_changed is True

    def test_the_operation_runs_once(self):
        post = _loaded(Post, tags=["c", "a", "b"])
        tags = post.tags
        calls = []

        def key(item):
            calls.append(item)
            if len(calls) > 3:
                raise ValueError("the key ran a second time")
            return item

        post.tags.sort(key=key)

        assert post.tags == ["a", "b", "c"]
        assert post.tags is tags
        assert len(calls) == 3

    def test_frozen_field_refuses_the_change(self):
        frozen = _loaded(Frozen, tags=["a"])

        with pytest.raises(ValidationError) as exc:
            frozen.tags.append("b")

        assert exc.value.messages == {"tags": ["is frozen and cannot be changed"]}
        assert frozen.tags == ["a"]

    def test_frozen_field_refuses_setting_an_item_to_itself(self):
        frozen = _loaded(Frozen, tags=["a"])

        with pytest.raises(ValidationError) as exc:
            frozen.tags[0] = frozen.tags[0]

        assert exc.value.messages == {"tags": ["is frozen and cannot be changed"]}

    def test_a_dict_field_refuses_a_value_json_cannot_hold(self):
        post = _loaded(Post, attrs={"a": 1})

        with pytest.raises(ValidationError) as exc:
            post.attrs["at"] = datetime(2026, 1, 1)

        assert exc.value.messages == {
            "attrs": ["Value at 'at' is of type datetime, which is not a JSON type"]
        }
        assert post.attrs == {"a": 1}
        assert post.state_.is_changed is False

    def test_a_method_that_raises_changes_nothing(self):
        post = _loaded(Post, tags=["a"])

        with pytest.raises(ValueError):
            post.tags.remove("missing")

        assert post.tags == ["a"]
        assert post.state_.is_changed is False

    def test_a_failed_change_leaves_other_fields_tracked(self):
        guarded = _loaded(Guarded, tags=["a"])

        with pytest.raises(ValidationError):
            guarded.tags.append("x")
        guarded.tags.append("b")

        assert guarded.tags == ["a", "b"]
        assert guarded.state_.is_changed is True


class TestAtomicChange:
    def test_invariant_waits_for_the_end_of_the_block(self):
        guarded = _loaded(Guarded, tags=["a"])

        with atomic_change(guarded):
            guarded.tags.append("x")
            guarded.tags.remove("x")

        assert guarded.tags == ["a"]
        assert guarded.state_.is_changed is True

    def test_failed_block_restores_the_list_and_keeps_it_tracked(self):
        guarded = _loaded(Guarded, tags=["a"])
        tags = guarded.tags

        with pytest.raises(ValidationError):
            with atomic_change(guarded):
                guarded.tags.append("b")
                guarded.tags.append("x")

        assert guarded.tags == ["a"]
        assert guarded.state_.is_changed is False

        tags.append("c")

        assert guarded.tags is tags
        assert guarded.tags == ["a", "c"]
        assert guarded.state_.is_changed is True

    @pytest.mark.parametrize(
        "change",
        [
            pytest.param(lambda items: items.reverse(), id="reverse"),
            pytest.param(lambda items: items.insert(0, {"k": 0}), id="insert"),
        ],
    )
    def test_failed_block_keeps_nested_references_on_their_items(self, change):
        guarded = _loaded(GuardedMeta, meta={"l": [{"k": 1}, {"k": 2}]})
        first, second = guarded.meta["l"]

        with pytest.raises(ValidationError):
            with atomic_change(guarded):
                change(guarded.meta["l"])
                guarded.meta["e"] = {"d": "x"}

        assert guarded.meta == {"l": [{"k": 1}, {"k": 2}]}
        assert guarded.meta["l"][0] is first
        assert guarded.meta["l"][1] is second

        first["k"] = 5

        assert guarded.meta == {"l": [{"k": 5}, {"k": 2}]}
        assert guarded.state_.is_changed is True


class TestDetachedContainers:
    def test_the_old_list_is_detached_after_an_assignment(self):
        post = _loaded(Post, tags=["z"])
        old = post.tags

        post.tags = ["a"]
        old.append("b")

        assert post.tags == ["a"]
        assert old == ["z", "b"]

    def test_assigning_another_entitys_list_copies_it(self):
        first = _loaded(Post, tags=["a"], attrs={"a": 1})
        second = _loaded(Post)

        second.tags = first.tags
        second.attrs = first.attrs
        second.tags.append("x")
        second.attrs["x"] = 1

        assert first.tags == ["a"]
        assert first.attrs == {"a": 1}
        assert first.state_.is_changed is False

    def test_a_deep_copy_holds_its_own_lists(self):
        first = _loaded(Post, tags=["a"], meta={"e": {"d": 1}})

        second = copy.deepcopy(first)
        second.tags.append("x")
        second.meta["e"]["d"] = 2

        assert first.tags == ["a"]
        assert first.meta == {"e": {"d": 1}}
        assert first.state_.is_changed is False
        assert second.state_.is_changed is True

    def test_a_shallow_copy_holds_its_own_lists(self):
        first = _loaded(Post, tags=["a"], meta={"e": {"d": 1}})

        second = copy.copy(first)
        second.tags.append("x")
        second.meta["e"]["d"] = 2

        assert first.tags == ["a"]
        assert first.meta == {"e": {"d": 1}}
        assert second.tags == ["a", "x"]

    def test_model_copy_with_an_update_tracks_the_new_value(self):
        first = _loaded(Post, tags=["a"], meta={"e": 1})

        second = first.model_copy(update={"tags": ["b"]})
        current_domain.repository_for(type(second)).add(second)
        second.tags.append("x")
        second.meta["f"] = 2

        assert second.tags == ["b", "x"]
        assert first.meta == {"e": 1}
        assert second.state_.is_changed is True

    def test_an_unpickled_entity_tracks_its_lists(self):
        post = pickle.loads(pickle.dumps(_loaded(Post, tags=["a"])))

        post.tags.append("b")

        assert post.tags == ["a", "b"]
        assert post.state_.is_changed is True

    def test_a_container_built_from_the_type_is_a_plain_value(self):
        post = _loaded(Post, tags=["a"], meta={"a": 1})

        built = type(post.tags)(["q"])
        built.append("z")
        keys = type(post.meta).fromkeys(["x"])

        assert built == ["q", "z"]
        assert keys == {"x": None}
        assert post.state_.is_changed is False


class TestSerialization:
    def test_to_dict_and_json_match_built_in_values(self):
        post = Post(tags=["a"], meta={"e": {"d": [1]}}, words=["w"], attrs={"a": 1})

        data = post.to_dict()

        assert type(data["tags"]) is list
        assert type(data["meta"]) is dict
        assert type(data["meta"]["e"]) is dict
        assert data["tags"] == ["a"] and data["meta"] == {"e": {"d": [1]}}
        assert json.dumps(post.tags) == json.dumps(["a"])
        assert json.dumps(post.meta) == json.dumps({"e": {"d": [1]}})

    def test_pickle_and_copy_give_built_in_values(self):
        post = Post(tags=["a"], meta={"e": {"d": 1}})

        restored = pickle.loads(pickle.dumps(post.meta))
        copied = copy.copy(post.tags)

        assert type(restored) is dict and type(restored["e"]) is dict
        assert type(copied) is list
        assert restored == {"e": {"d": 1}} and copied == ["a"]

    def test_the_container_compares_as_a_built_in(self):
        post = Post(tags=["a"], meta={"a": 1})

        assert isinstance(post.tags, list) and isinstance(post.meta, dict)
        assert post.tags == ["a"] and post.meta == {"a": 1}
        assert repr(post.tags) == repr(["a"])


class TestLoadedEntity:
    def test_building_an_entity_does_not_mark_it_changed(self):
        post = Post(tags=["a"], meta={"e": {}})

        assert post.state_.is_changed is False
