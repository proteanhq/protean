from protean.utils.query import Node


def test_node_equals_matching_node():
    assert Node() == Node()


def test_node_equality_with_unrelated_object_is_false():
    """A Node compared to a non-Node is unequal and raises no ``AttributeError``.

    ``Node.__eq__`` returns ``NotImplemented`` for an unrelated object, and Python
    turns that into ``False``.
    """
    node = Node()
    assert (node == "not a node") is False
    assert (node == 42) is False
    assert (node == object()) is False
    assert node != "not a node"
