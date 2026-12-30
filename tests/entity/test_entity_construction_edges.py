import pytest

from protean import Aggregate, Entity, Projection, ValueObject
from protean.core import entity as entity_module
from protean.core.entity import _init_context
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import ValueObject as ValueObjectField
from protean.fields import auto, field


class Address(ValueObject):
    street: str | None = field(max_length=50, default=None)


class Shop(Aggregate):
    name: str | None = field(max_length=5, default=None)
    city: str | None = field(max_length=5, default=None)
    address = ValueObjectField(Address, required=True)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Shop)
    test_domain.register(Address)
    test_domain.init(traverse=False)


class TestAutoIdInjection:
    def test_a_declared_id_that_is_not_the_identifier_raises(self):
        with pytest.raises(IncorrectUsageError) as exc:

            class PlainId(Entity):
                id: str = "fixed"
                name: str | None = None

        assert "`PlainId` declares a field named `id`" in str(exc.value)
        assert "identifier=True" in str(exc.value)


class TestModelConstruct:
    def test_model_construct_runs_post_init_with_no_init_context(self):
        depth = len(getattr(_init_context, "stack", []))

        shop = Shop.model_construct(id="1", name="Corner")

        assert shop.name == "Corner"
        assert shop.address is None
        assert shop._initialized is True
        assert len(getattr(_init_context, "stack", [])) == depth


class TestCollectedErrors:
    def test_a_field_error_comes_before_a_missing_required_value_object(self):
        with pytest.raises(ValidationError) as exc:
            Shop(name="Too long a name")

        assert list(exc.value.messages) == ["name", "address"]
        assert exc.value.messages["address"] == ["is required"]

    def test_update_data_collects_template_and_keyword_errors(self):
        shop = Shop(name="Shop", address=Address(street="Main"))

        with pytest.raises(ValidationError) as exc:
            shop._update_data({"name": "Too long a name"}, city="Too long a city")

        assert list(exc.value.messages) == ["name", "city"]

    def test_update_data_collects_errors_for_one_field_from_both_sources(self):
        shop = Shop(name="Shop", address=Address(street="Main"))

        with pytest.raises(ValidationError) as exc:
            shop._update_data({"name": "Too long a name"}, name="Another long name")

        assert len(exc.value.messages["name"]) == 2


def _replaced_helper(*args, **kwargs):
    raise AssertionError("a subclass method replaced a framework helper")


# Every module-level helper in ``protean.core.entity``, as a method that raises.
_SAME_NAMED_METHODS = {
    name: _replaced_helper
    for name, obj in vars(entity_module).items()
    if name.startswith("_")
    and not name.startswith("__")
    and callable(obj)
    and getattr(obj, "__module__", None) == entity_module.__name__
    and not isinstance(obj, type)
    and name not in vars(Entity)
}

ShadowingOrder = type(
    "ShadowingOrder",
    (Aggregate,),
    {
        "__annotations__": {
            "name": str | None,
            "address": Address | None,
            "lines": list["ShadowingLine"],
        },
        "name": field(max_length=10, default=None),
        "address": None,
        "lines": field(default_factory=list),
        **_SAME_NAMED_METHODS,
    },
)
ShadowingLine = type(
    "ShadowingLine",
    (Entity,),
    {
        "__annotations__": {"sku": str | None},
        "sku": field(max_length=10, default=None),
        **_SAME_NAMED_METHODS,
    },
    part_of=ShadowingOrder,
)
ShadowingView = type(
    "ShadowingView",
    (Projection,),
    {
        "__annotations__": {"view_id": str, "address": Address | None},
        "view_id": auto(identifier=True),
        "address": None,
        **_SAME_NAMED_METHODS,
    },
)


class TestSubclassMethodsDoNotReplaceHelpers:
    def test_the_attack_covers_the_init_helpers(self):
        assert {
            "_split_init_values",
            "_apply_hierarchy",
            "_pop_flattened_value_object_keys",
            "_write_shadow_values",
            "_set_descriptor_field",
            "_precheck_model_field",
            "_run_own_invariants",
        } <= set(_SAME_NAMED_METHODS)

    def test_aggregate_and_entity_build_and_update_normally(self, test_domain):
        test_domain.register(ShadowingOrder)
        test_domain.register(ShadowingLine)
        test_domain.init(traverse=False)

        order = ShadowingOrder(
            name="First",
            address=Address(street="Main"),
            lines=[ShadowingLine(sku="A1")],
        )
        order.name = "Second"
        order.address = Address(street="High")
        order.lines.append(ShadowingLine(sku="B2"))

        assert order.name == "Second"
        assert order.address == Address(street="High")
        assert [line.sku for line in order.lines] == ["A1", "B2"]
        assert order.lines[0]._root is order

    def test_projection_builds_normally(self, test_domain):
        test_domain.register(ShadowingView)
        test_domain.init(traverse=False)

        view = ShadowingView(view_id="1", address=Address(street="Main"))

        assert view.address == Address(street="Main")
