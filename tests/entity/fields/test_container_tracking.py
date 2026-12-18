"""An in-place change to a list or dict field is an assignment to the field."""

import copy
import json
import pickle
from datetime import datetime
from typing import Any

import pytest

from protean import Aggregate
from protean.core.aggregate import atomic_change
from protean.core.entity import invariant
from protean.exceptions import ValidationError
from protean.fields import Dict, List, String, field


class Post(Aggregate):
    tags: list[str] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)
    words = List(content_type=String())
    attrs = Dict()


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


@pytest.fixture(autouse=True)
def register(test_domain):
    for element in (Post, Capped, Frozen, Guarded):
        test_domain.register(element)
    test_domain.init(traverse=False)


def _loaded(cls, **values):
    """Build ``cls`` and return it in the state of an entity loaded from a store."""
    entity = cls(**values)
    entity.state_.mark_saved()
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
        post.state_.mark_saved()
        item["k"] = 2

        assert post.state_.is_changed is True

        assert post.meta == {"tags": [{"k": 0}, {"k": 2}]}

    def test_a_replaced_nested_container_is_detached(self):
        post = _loaded(Post, meta={"email": {"daily": False}})
        old = post.meta["email"]

        post.meta["email"] = {"weekly": True}
        post.state_.mark_saved()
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

    def test_frozen_field_refuses_the_change(self):
        frozen = _loaded(Frozen, tags=["a"])

        with pytest.raises(ValidationError) as exc:
            frozen.tags.append("b")

        assert exc.value.messages == {"tags": ["is frozen and cannot be changed"]}
        assert frozen.tags == ["a"]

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

        with pytest.raises(ValidationError):
            with atomic_change(guarded):
                guarded.tags.append("b")
                guarded.tags.append("x")

        assert guarded.tags == ["a"]
        assert guarded.state_.is_changed is False

        guarded.tags.append("c")

        assert guarded.tags == ["a", "c"]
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
        post = _loaded(Post, tags=["a"], meta={"e": {}})

        assert post.state_.is_changed is False
