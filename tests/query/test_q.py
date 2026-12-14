import copy

import pytest

from protean import Q
from protean.utils.query import Node, RegisterLookupMixin


class TestQ:
    def test_deconstruct(self):
        q = Q(price__gt=10.0)
        path, args, kwargs = q.deconstruct()
        assert path == "protean.utils.query.Q"
        assert args == ()
        assert kwargs == {"price__gt": 10.0}

    def test_deconstruct_negated(self):
        q = ~Q(price__gt=10.0)
        _path, args, kwargs = q.deconstruct()
        assert args == ()
        assert kwargs == {
            "price__gt": 10.0,
            "_negated": True,
        }

    def test_deconstruct_or(self):
        q1 = Q(price__gt=10.0)
        q2 = Q(price=11.0)
        q3 = q1 | q2
        _path, args, kwargs = q3.deconstruct()
        assert args == (
            ("price__gt", 10.0),
            ("price", 11.0),
        )
        assert kwargs == {"_connector": "OR"}

    def test_deconstruct_and(self):
        q1 = Q(price__gt=10.0)
        q2 = Q(price=11.0)
        q = q1 & q2
        _path, args, kwargs = q.deconstruct()
        assert args == (
            ("price__gt", 10.0),
            ("price", 11.0),
        )
        assert kwargs == {}

    def test_deconstruct_multiple_kwargs(self):
        q = Q(price__gt=10.0, price=11.0)
        _path, args, kwargs = q.deconstruct()
        assert args == (
            ("price", 11.0),
            ("price__gt", 10.0),
        )
        assert kwargs == {}

    def test_reconstruct(self):
        q = Q(price__gt=10.0)
        _path, args, kwargs = q.deconstruct()
        assert Q(*args, **kwargs) == q

    def test_reconstruct_negated(self):
        q = ~Q(price__gt=10.0)
        _path, args, kwargs = q.deconstruct()
        assert Q(*args, **kwargs) == q

    def test_reconstruct_or(self):
        q1 = Q(price__gt=10.0)
        q2 = Q(price=11.0)
        q = q1 | q2
        _path, args, kwargs = q.deconstruct()
        assert Q(*args, **kwargs) == q

    def test_reconstruct_and(self):
        q1 = Q(price__gt=10.0)
        q2 = Q(price=11.0)
        q = q1 & q2
        _path, args, kwargs = q.deconstruct()
        assert Q(*args, **kwargs) == q

    def test_deconstruct_single_child(self):
        q = Q(name="Alice")
        path, args, kwargs = q.deconstruct()
        assert args == ()
        assert kwargs == {"name": "Alice"}
        assert "Q" in path

    def test_deconstruct_multiple_children(self):
        q = Q(name="Alice", age=30)
        _path, args, kwargs = q.deconstruct()
        assert args == (("age", 30), ("name", "Alice"))
        assert kwargs == {}

    def test_deconstruct_non_default_connector(self):
        q1 = Q(name="Alice")
        q2 = Q(age=30)
        q = q1 | q2
        _path, _args, kwargs = q.deconstruct()
        assert kwargs.get("_connector") == Q.OR

    def test_deconstruct_negated_flag(self):
        q = ~Q(name="Alice")
        _path, _args, kwargs = q.deconstruct()
        assert kwargs.get("_negated") is True


class TestQInvert:
    def test_invert_single_condition_keeps_the_flat_tree(self):
        assert ~Q(a=1) == Q(a=1, _negated=True)

    def test_invert_empty_q_stays_empty(self):
        assert not ~Q()

    def test_repeated_invert_of_empty_q_stays_empty(self):
        assert not ~~Q()
        assert not ~~~Q()


class TestDelistLookup:
    def test_delist_lookup_by_name(self):
        class FakeLookup:
            lookup_name = "test_lookup"

        class MyMixin(RegisterLookupMixin):
            pass

        MyMixin.register_lookup(FakeLookup)
        assert "test_lookup" in MyMixin.get_lookups()

        MyMixin._delist_lookup(FakeLookup)
        MyMixin._clear_cached_lookups()
        assert "test_lookup" not in MyMixin.get_lookups()

    def test_delist_lookup_with_explicit_name(self):
        class FakeLookup:
            lookup_name = "original_name"

        class MyMixin(RegisterLookupMixin):
            pass

        MyMixin.register_lookup(FakeLookup, lookup_name="custom_name")
        assert "custom_name" in MyMixin.get_lookups()

        MyMixin._delist_lookup(FakeLookup, lookup_name="custom_name")
        MyMixin._clear_cached_lookups()
        assert "custom_name" not in MyMixin.get_lookups()


class TestNodeNewInstance:
    def test_new_instance_creates_node(self):
        node = Node._new_instance(children=[("a", 1)], connector="AND", negated=False)
        assert isinstance(node, Node)
        assert node.children == [("a", 1)]
        assert node.connector == "AND"
        assert node.negated is False

    def test_new_instance_preserves_subclass(self):
        node = Q._new_instance(children=[("b", 2)], connector="OR", negated=True)
        assert type(node) is Q
        assert node.children == [("b", 2)]
        assert node.negated is True


class TestNodeEquality:
    def test_nodes_with_the_same_parts_are_equal(self):
        assert Node([("a", 1)], "AND", False) == Node([("a", 1)], "AND", False)

    @pytest.mark.parametrize(
        "other",
        [
            Q(a=1),
            Node([("a", 1)], "OR", False),
            Node([("a", 1)], "AND", True),
            Node([("a", 2)], "AND", False),
        ],
        ids=["class", "connector", "negated", "children"],
    )
    def test_nodes_that_differ_in_one_part_are_not_equal(self, other):
        assert Node([("a", 1)], "AND", False) != other


class TestNodeContains:
    def test_contains_direct_child(self):
        child = ("name", "Alice")
        node = Node(children=[child, ("age", 30)])
        assert child in node
        assert ("missing", "value") not in node

    def test_contains_node_child(self):
        child_node = Node(children=[("x", 1)])
        parent = Node(children=[child_node])
        assert child_node in parent


class TestNodeAdd:
    def test_add_duplicate_data_returns_data(self):
        child = ("name", "Alice")
        node = Node(children=[child], connector="AND")
        result = node.add(child, "AND")
        assert result == child
        assert len(node.children) == 1

    def test_add_with_squash_false(self):
        node = Node(children=[("a", 1)], connector="AND")
        new_data = ("b", 2)
        result = node.add(new_data, "AND", squash=False)
        assert result == new_data
        assert new_data in node.children
        assert len(node.children) == 2

    def test_add_with_different_connector(self):
        node = Node(children=[("a", 1), ("b", 2)], connector="AND")
        new_data = ("c", 3)
        result = node.add(new_data, "OR")
        assert result == new_data
        assert node.connector == "OR"
        assert len(node.children) == 2
        assert node.children[1] == new_data
        assert isinstance(node.children[0], Node)
        assert node.children[0].connector == "AND"

    def test_add_same_connector_non_squashable_node(self):
        node = Node(children=[("a", 1)], connector="AND")
        negated_node = Node(children=[("b", 2)], connector="AND", negated=True)
        result = node.add(negated_node, "AND")
        assert result == negated_node
        assert len(node.children) == 2

    def test_add_same_connector_squashable_node(self):
        node = Node(children=[("a", 1), ("b", 2)], connector="AND")
        squashable = Node(children=[("c", 3), ("d", 4)], connector="AND")
        result = node.add(squashable, "AND")
        assert result is node
        assert len(node.children) == 4

    def test_add_single_child_node_squashed(self):
        node = Node(children=[("a", 1)], connector="AND")
        single = Node(children=[("b", 2)], connector="OR")
        result = node.add(single, "AND")
        assert result is node
        assert ("b", 2) in node.children


class TestNodeDunderMethods:
    def test_str_negated(self):
        node = Node(children=[("a", 1)], connector="AND", negated=True)
        assert "NOT" in str(node)

    def test_repr(self):
        node = Node(children=[("a", 1)], connector="AND")
        assert "Node" in repr(node)

    def test_deepcopy(self):
        original = Node(children=[("a", 1), ("b", 2)], connector="AND")
        copied = copy.deepcopy(original)
        assert copied == original
        assert copied is not original
        assert copied.children is not original.children

    def test_len(self):
        node = Node(children=[("a", 1), ("b", 2)])
        assert len(node) == 2

    def test_bool_true(self):
        node = Node(children=[("a", 1)])
        assert bool(node) is True

    def test_bool_false(self):
        node = Node()
        assert bool(node) is False

    def test_eq(self):
        n1 = Node(children=[("a", 1)], connector="AND")
        n2 = Node(children=[("a", 1)], connector="AND")
        assert n1 == n2

    def test_negate(self):
        node = Node(children=[("a", 1)])
        assert node.negated is False
        node.negate()
        assert node.negated is True


class TestQCombine:
    def test_combine_with_non_q_raises_typeerror(self):
        q = Q(name="Alice")
        with pytest.raises(TypeError):
            q._combine("not a Q", "AND")

    def test_combine_with_empty_other(self):
        q = Q(name="Alice")
        empty = Q()
        result = q._combine(empty, "AND")
        assert result == q
        assert result is not q

    def test_combine_with_empty_self(self):
        empty = Q()
        q = Q(name="Alice")
        result = empty._combine(q, "AND")
        assert result == q
        assert result is not q

    def test_or_operator(self):
        q1 = Q(name="Alice")
        q2 = Q(age=30)
        result = q1 | q2
        assert result.connector == Q.OR

    def test_and_operator(self):
        q1 = Q(name="Alice")
        q2 = Q(age=30)
        result = q1 & q2
        assert result.connector == Q.AND

    def test_invert(self):
        q = Q(name="Alice")
        result = ~q
        assert result.negated is True
