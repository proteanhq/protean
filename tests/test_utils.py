import pytest

from protean import Domain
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


def _identity_domain(identity_function=None, **config):
    return Domain(
        name="Identity", config=config, identity_function=identity_function
    ).domain_context()


def test_unknown_identity_type_raises_exception():
    with _identity_domain(identity_type="foo"):
        with pytest.raises(ConfigurationError) as exc:
            _generate_identity()

    assert str(exc.value) == "Unknown Identity Type 'foo'"


def test_unknown_identity_strategy_raises_exception():
    with _identity_domain(identity_strategy="unknown"):
        with pytest.raises(ConfigurationError) as exc:
            _generate_identity()

    assert str(exc.value) == "Unknown Identity Strategy unknown"


def test_function_identity_strategy_with_invalid_function():
    with _identity_domain("not_callable", identity_strategy="function"):
        with pytest.raises(ConfigurationError) as exc:
            _generate_identity()

    assert str(exc.value) == "Identity function is invalid"


def test_function_identity_strategy_with_valid_function():
    counter = [0]

    def custom_id_fn():
        counter[0] += 1
        return f"custom-{counter[0]}"

    with _identity_domain(custom_id_fn, identity_strategy="function"):
        assert _generate_identity() == "custom-1"
        assert _generate_identity() == "custom-2"


@pytest.mark.no_test_domain
def test_generating_an_identity_needs_an_active_domain():
    with pytest.warns(UserWarning, match="Working outside of domain context"):
        with pytest.raises(AttributeError):
            _generate_identity()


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
