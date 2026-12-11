# ``_derive_element_class`` recreates a class with ``type()``, and each method's
# ``__class__`` closure cell still refers to the original class. Zero-argument
# ``super()`` (PEP 3135) fails until ``_rebind_class_cells`` points the cells at
# the new class.

import types

import pytest

from protean.core.entity import invariant
from protean.domain import Domain
from protean.exceptions import ValidationError
from protean.fields import Identifier, Integer, String
from protean.utils import (
    _fix_function_class_cell,
    _rebind_class_cells,
    _rebuild_function_with_new_class_cell,
    clone_class,
)


def _make_domain() -> Domain:
    return Domain(name="TestSuperFix")


class TestDomainServiceSuperWithDecorator:
    def test_super_init_works_with_decorator(self):
        domain = _make_domain()

        @domain.aggregate
        class Order:
            customer_id: Identifier(required=True)

        @domain.aggregate
        class Inventory:
            product_id: Identifier(required=True)
            quantity: Integer()

        @domain.domain_service(part_of=[Order, Inventory])
        class OrderPlacementService:
            def __init__(self, order, inventories):
                super().__init__(order, *inventories)
                self.order = order
                self.inventories = inventories

            def place_order(self):
                return self.order, self.inventories

        domain.init(traverse=False)

        with domain.domain_context():
            order = Order(customer_id="1")
            inv = Inventory(product_id="p1", quantity=10)

            service = OrderPlacementService(order, [inv])
            assert service.order is order
            assert service.inventories == [inv]

    def test_super_init_in_callable_class_with_decorator(self):
        domain = _make_domain()

        @domain.aggregate
        class Order:
            customer_id: Identifier(required=True)

        @domain.aggregate
        class Inventory:
            product_id: Identifier(required=True)
            quantity: Integer()

        @domain.domain_service(part_of=[Order, Inventory])
        class place_order:
            def __init__(self, order, inventories):
                super().__init__(order, *inventories)
                self.order = order
                self.inventories = inventories

            def __call__(self):
                return "placed"

        domain.init(traverse=False)

        with domain.domain_context():
            order = Order(customer_id="1")
            inv = Inventory(product_id="p1", quantity=10)

            service = place_order(order, [inv])
            assert service() == "placed"


class TestInvariantAttributesPreserved:
    def test_invariant_markers_preserved_after_rebinding(self):
        domain = _make_domain()

        @domain.aggregate
        class Order:
            customer_id: Identifier(required=True)
            payment_id: Identifier()

        @domain.aggregate
        class Inventory:
            product_id: Identifier(required=True)
            quantity: Integer()

        @domain.domain_service(part_of=[Order, Inventory])
        class OrderPlacementService:
            def __init__(self, order, inventories):
                super().__init__(order, *inventories)
                self.order = order
                self.inventories = inventories

            @invariant.pre
            def order_must_have_payment(self):
                if not self.order.payment_id:
                    raise ValidationError(
                        {"_service": ["Order must have a valid payment"]}
                    )

            def place_order(self):
                return "placed"

        domain.init(traverse=False)

        assert "order_must_have_payment" in OrderPlacementService._invariants["pre"]

        with domain.domain_context():
            order = Order(customer_id="1")
            inv = Inventory(product_id="p1", quantity=10)
            service = OrderPlacementService(order, [inv])

            with pytest.raises(ValidationError):
                service.place_order()


class TestMethodsWithoutSuperUnaffected:
    def test_regular_methods_still_work(self):
        domain = _make_domain()

        @domain.aggregate
        class Agg1:
            name: String()

        @domain.aggregate
        class Agg2:
            name: String()

        @domain.domain_service(part_of=[Agg1, Agg2])
        class SomeService:
            @classmethod
            def do_work(cls, a1, a2):
                return f"{a1.name}-{a2.name}"

        domain.init(traverse=False)

        with domain.domain_context():
            a1 = Agg1(name="hello")
            a2 = Agg2(name="world")
            assert SomeService.do_work(a1, a2) == "hello-world"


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
