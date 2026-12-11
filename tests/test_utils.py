import pytest

from protean.exceptions import ConfigurationError
from protean.utils import (
    _convert_str_values_to_list,
    _generate_identity,
    clone_class,
    get_version,
)


def test_convert_str_values_to_list():
    assert _convert_str_values_to_list(None) == []
    assert _convert_str_values_to_list("") == []
    assert _convert_str_values_to_list("test") == ["test"]
    assert _convert_str_values_to_list(["a", "b"]) == ["a", "b"]
    assert _convert_str_values_to_list([1, 2, 3]) == [1, 2, 3]
    assert _convert_str_values_to_list((1, 2, 3)) == [1, 2, 3]
    assert _convert_str_values_to_list({1, 2, 3}) == [1, 2, 3]
    assert _convert_str_values_to_list({"a": 1, "b": 2}) == ["a", "b"]

    with pytest.raises(TypeError):
        _convert_str_values_to_list(10)

    with pytest.raises(TypeError):
        _convert_str_values_to_list(10.5)

    with pytest.raises(TypeError):
        _convert_str_values_to_list(True)

    class TestObject:
        pass

    with pytest.raises(TypeError):
        _convert_str_values_to_list(TestObject())


def test_unknown_identity_type_raises_exception():
    with pytest.raises(ConfigurationError) as exc:
        _generate_identity(identity_type="foo")

    assert str(exc.value) == "Unknown Identity Type 'foo'"


def test_unknown_identity_strategy_raises_exception():
    with pytest.raises(ConfigurationError) as exc:
        _generate_identity(identity_strategy="unknown")
    assert "Unknown Identity Strategy" in str(exc.value)


def test_function_identity_strategy_with_invalid_function():
    with pytest.raises(ConfigurationError) as exc:
        _generate_identity(
            identity_strategy="function", identity_function="not_callable"
        )
    assert "Identity function is invalid" in str(exc.value)


def test_function_identity_strategy_with_valid_function():
    counter = [0]

    def custom_id_fn():
        counter[0] += 1
        return f"custom-{counter[0]}"

    result = _generate_identity(
        identity_strategy="function", identity_function=custom_id_fn
    )
    assert result == "custom-1"


@pytest.mark.no_test_domain
def test_function_identity_strategy_without_type_needs_an_active_domain():
    # With no identity type passed, the function strategy reads the identity type
    # from the active domain, so it raises when no domain is active.
    with pytest.warns(UserWarning, match="Working outside of domain context"):
        with pytest.raises(AttributeError):
            _generate_identity(
                identity_strategy="function", identity_function=lambda: "custom-1"
            )


def test_get_version():
    version = get_version()
    assert isinstance(version, str)
    assert len(version) > 0


class TestCloneClassSlotsAsString:
    def test_clone_class_with_string_slots(self):
        class SlottedClass:
            __slots__ = "value"  # noqa: PLC0205  # a string __slots__ is the input under test

            def __init__(self, value):
                self.value = value

        cloned = clone_class(SlottedClass, "ClonedSlotted")
        assert cloned.__name__ == "ClonedSlotted"
        instance = cloned(42)
        assert instance.value == 42
