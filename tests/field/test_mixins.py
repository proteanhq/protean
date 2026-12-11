import pytest

from protean.fields.mixins import NOT_PROVIDED, FieldCacheMixin, FieldDescriptorMixin


class MockState:
    def __init__(self, initial_cache=None):
        self.fields_cache = initial_cache or {}


class MockInstance:
    def __init__(self, initial_cache=None):
        self.state_ = MockState(initial_cache)


class TestMixin(FieldCacheMixin):
    def get_cache_name(self):
        return "test_cache"


class TestFieldCacheMixin:
    def test_get_cache_name_raises_not_implemented_error(self):
        mixin = FieldCacheMixin()

        with pytest.raises(NotImplementedError):
            mixin.get_cache_name()

    def test_get_cached_value_with_default_when_key_not_found(self):
        mixin = TestMixin()
        instance = MockInstance()
        default_value = "default_test_value"

        result = mixin.get_cached_value(instance, default=default_value)
        assert result == default_value

    def test_get_cached_value_raises_key_error_when_no_default(self):
        mixin = TestMixin()
        instance = MockInstance()

        with pytest.raises(KeyError):
            mixin.get_cached_value(instance)

    def test_is_cached_returns_true_when_key_exists(self):
        mixin = TestMixin()
        instance = MockInstance({"test_cache": "cached_value"})

        assert mixin.is_cached(instance) is True

    def test_is_cached_returns_false_when_key_not_exists(self):
        mixin = TestMixin()
        instance = MockInstance()

        assert mixin.is_cached(instance) is False

    def test_set_cached_value_sets_value_in_cache(self):
        mixin = TestMixin()
        instance = MockInstance()
        test_value = "test_cached_value"

        mixin.set_cached_value(instance, test_value)

        assert instance.state_.fields_cache["test_cache"] == test_value

    def test_delete_cached_value_removes_value_from_cache(self):
        mixin = TestMixin()
        instance = MockInstance({"test_cache": "cached_value"})

        mixin.delete_cached_value(instance)

        assert "test_cache" not in instance.state_.fields_cache

    def test_delete_cached_value_handles_missing_key(self):
        mixin = TestMixin()
        instance = MockInstance()

        mixin.delete_cached_value(instance)

        assert len(instance.state_.fields_cache) == 0


class TestFieldDescriptorMixin:
    def test_get_raises_not_implemented_error(self):
        mixin = FieldDescriptorMixin()

        with pytest.raises(NotImplementedError):
            mixin.__get__(None, None)

    def test_set_raises_not_implemented_error(self):
        mixin = FieldDescriptorMixin()

        with pytest.raises(NotImplementedError):
            mixin.__set__(None, None)

    def test_delete_raises_not_implemented_error(self):
        mixin = FieldDescriptorMixin()

        with pytest.raises(NotImplementedError):
            mixin.__delete__(None)

    def test_field_descriptor_mixin_init(self):
        mixin = FieldDescriptorMixin(description="Test field", referenced_as="test_ref")

        assert mixin.field_name is None
        assert mixin.attribute_name is None
        assert mixin.description == "Test field"
        assert mixin.referenced_as == "test_ref"

    def test_field_descriptor_mixin_set_name(self):
        mixin = FieldDescriptorMixin()

        class DummyEntity:
            pass

        mixin.__set_name__(DummyEntity, "test_field")

        assert mixin.field_name == "test_field"
        assert mixin.attribute_name == "test_field"
        assert mixin._entity_cls == DummyEntity

    def test_field_descriptor_mixin_get_attribute_name_with_referenced_as(self):
        mixin = FieldDescriptorMixin(referenced_as="custom_name")
        mixin.field_name = "original_name"

        assert mixin.get_attribute_name() == "custom_name"

    def test_field_descriptor_mixin_get_attribute_name_without_referenced_as(self):
        mixin = FieldDescriptorMixin()
        mixin.field_name = "original_name"

        assert mixin.get_attribute_name() == "original_name"


class TestNOT_PROVIDED:
    def test_not_provided_is_unique_object(self):
        assert NOT_PROVIDED is not None
        assert NOT_PROVIDED is not False
        assert NOT_PROVIDED != ""
        assert NOT_PROVIDED != 0
        assert NOT_PROVIDED != []
        assert NOT_PROVIDED != {}

        from protean.fields.mixins import NOT_PROVIDED as NOT_PROVIDED_2

        assert NOT_PROVIDED is NOT_PROVIDED_2
