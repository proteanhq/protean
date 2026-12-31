# ``clone_class`` creates a class with ``type()``, and each method's
# ``__class__`` closure cell still refers to the original class. Zero-argument
# ``super()`` (PEP 3135) fails until ``_rebind_class_cells`` points the cells at
# the new class.

import types

from protean.utils import (
    _fix_function_class_cell,
    _rebind_class_cells,
    _rebuild_function_with_new_class_cell,
    clone_class,
)


class TestCloneClassSuper:
    def test_cloned_class_super_works(self):
        class Base:
            def greet(self):
                return "base"

        class Child(Base):
            def greet(self):
                return "child+" + super().greet()

        cloned = clone_class(Child, "ClonedChild")
        instance = cloned()
        assert instance.greet() == "child+base"


class TestRebuildFunctionEdgeCases:
    def test_none_func_returns_none(self):
        assert _rebuild_function_with_new_class_cell(None, object, object) is None

    def test_non_function_returns_none(self):
        assert (
            _rebuild_function_with_new_class_cell("not a function", object, object)
            is None
        )

    def test_no_class_freevar_returns_none(self):
        def plain():
            pass

        assert _rebuild_function_with_new_class_cell(plain, object, object) is None

    # A test cannot reach the ``closure is None`` guard. CPython never creates a
    # function with ``__class__`` in ``co_freevars`` and no closure.
    # ``__closure__`` is read-only on the immutable ``function`` type, so a test
    # cannot set it to ``None``.

    def test_empty_cell_returns_none(self):
        # Reading ``cell_contents`` of an empty cell raises ``ValueError``.
        empty_cell = types.CellType()

        class Original:
            def method(self):
                return super()

        func = Original.__dict__["method"]
        idx = func.__code__.co_freevars.index("__class__")
        new_closure = list(func.__closure__)
        new_closure[idx] = empty_cell
        synthetic = types.FunctionType(
            func.__code__,
            func.__globals__,
            "synthetic",
            func.__defaults__,
            tuple(new_closure),
        )
        assert (
            _rebuild_function_with_new_class_cell(synthetic, object, Original) is None
        )

    def test_cell_points_to_different_class_returns_none(self):
        class Original:
            def method(self):
                return super()

        class Unrelated:
            pass

        func = Original.__dict__["method"]
        # The cell holds ``Original``, which does not match ``Unrelated``.
        assert _rebuild_function_with_new_class_cell(func, object, Unrelated) is None

    def test_qualname_without_class_prefix(self):
        class Original:
            def method(self):
                return super()

        class NewClass:
            pass

        func = Original.__dict__["method"]
        func.__qualname__ = "some_unrelated_qualname"

        result = _rebuild_function_with_new_class_cell(func, NewClass, Original)
        assert result is not None
        assert result.__qualname__ == "some_unrelated_qualname"


class TestFixFunctionClassCellEdgeCases:
    def test_classmethod_with_super(self):
        class Original:
            @classmethod
            def cm(cls):
                return super()

        class NewClass:
            pass

        cm_descriptor = Original.__dict__["cm"]
        result = _fix_function_class_cell(cm_descriptor, NewClass, Original)
        assert result is not None
        assert isinstance(result, classmethod)

    def test_staticmethod_without_super_returns_none(self):
        class Original:
            @staticmethod
            def sm():
                return 42

        class NewClass:
            pass

        sm_descriptor = Original.__dict__["sm"]
        result = _fix_function_class_cell(sm_descriptor, NewClass, Original)
        assert result is None

    def test_property_getter_with_super(self):
        class Base:
            @property
            def val(self):
                return 1

        class Original(Base):
            @property
            def val(self):
                return super().val + 1

        prop = Original.__dict__["val"]
        result = _fix_function_class_cell(prop, type("New", (Base,), {}), Original)
        assert result is not None
        assert isinstance(result, property)

    def test_property_setter_with_super(self):
        class Base:
            @property
            def val(self):
                return self._val

            @val.setter
            def val(self, value):
                self._val = value

        class Original(Base):
            @Base.val.setter
            def val(self, value):
                super().__init__()  # The call creates the ``__class__`` cell.
                self._val = value * 2

        prop = Original.__dict__["val"]
        result = _fix_function_class_cell(prop, type("New", (Base,), {}), Original)
        assert result is not None
        assert isinstance(result, property)

    def test_property_deleter_with_super(self):
        class Base:
            @property
            def val(self):
                return getattr(self, "_val", None)

            @val.deleter
            def val(self):
                self._val = None

        class Original(Base):
            @Base.val.deleter
            def val(self):
                super().__init__()  # The call creates the ``__class__`` cell.
                self._val = None

        prop = Original.__dict__["val"]
        result = _fix_function_class_cell(prop, type("New", (Base,), {}), Original)
        assert result is not None
        assert isinstance(result, property)

    def test_property_without_super_returns_none(self):
        class Original:
            @property
            def val(self):
                return 42

        result = _fix_function_class_cell(Original.__dict__["val"], object, Original)
        assert result is None

    def test_non_descriptor_returns_none(self):
        assert _fix_function_class_cell(42, object, object) is None
        assert _fix_function_class_cell("string", object, object) is None
        assert _fix_function_class_cell([1, 2, 3], object, object) is None


class TestRebindClassCellsEdgeCases:
    def test_type_recreation_with_super_in_classmethod(self):
        class Base:
            @classmethod
            def greet(cls):
                return "base"

        class Original(Base):
            @classmethod
            def greet(cls):
                return "child+" + super().greet()

        # These steps copy how ``_derive_element_class`` recreates a class with
        # ``type()``.
        new_dict = Original.__dict__.copy()
        new_dict.pop("__dict__", None)
        NewClass = type("NewClass", (Base,), new_dict)
        _rebind_class_cells(NewClass, Original)

        assert NewClass.greet() == "child+base"

    def test_type_recreation_with_super_in_property(self):
        class Base:
            @property
            def val(self):
                return 10

        class Original(Base):
            @property
            def val(self):
                return super().val + 5

        new_dict = Original.__dict__.copy()
        new_dict.pop("__dict__", None)
        NewClass = type("NewClass", (Base,), new_dict)
        _rebind_class_cells(NewClass, Original)

        instance = NewClass()
        assert instance.val == 15
