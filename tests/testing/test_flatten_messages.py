from protean.testing import _flatten_messages


def test_flatten_messages_from_dict():
    messages = {"field_a": ["msg1", "msg2"], "field_b": ["msg3"]}

    assert _flatten_messages(messages) == ["msg1", "msg2", "msg3"]


def test_flatten_messages_from_string():
    assert _flatten_messages("boom") == ["boom"]


def test_flatten_messages_from_list_returns_a_new_list():
    messages = ["a", "b"]

    result = _flatten_messages(messages)

    assert result == ["a", "b"]
    assert result is not messages
