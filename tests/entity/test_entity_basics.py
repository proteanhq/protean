from uuid import uuid4

import pytest

from protean import Aggregate, Entity
from protean.core.entity import invariant
from protean.exceptions import NotSupportedError, ValidationError
from protean.fields import field
from protean.utils.globals import current_domain


class Warehouse(Aggregate):
    id: str = field(
        identifier=True, default_factory=lambda: str(uuid4()), max_length=50
    )
    name: str = field(max_length=50)
    products: list["Product"] = field(default_factory=list)
    strict_products: list["StrictProduct"] = field(default_factory=list)


class Product(Entity, part_of=Warehouse):
    id: str = field(
        identifier=True, default_factory=lambda: str(uuid4()), max_length=50
    )
    name: str = field(max_length=50)
    price: float = field(min_value=0)
    quantity: int = 0

    @invariant.post
    def price_must_be_positive(self):
        if self.price <= 0:
            raise ValidationError({"price": ["Price must be positive"]})


class StrictProduct(Entity, part_of=Warehouse):
    """A product sold from a warehouse until it is discontinued."""

    id: str = field(
        identifier=True, default_factory=lambda: str(uuid4()), max_length=50
    )
    name: str
    status: str = "active"
    price: float = 0.0

    @invariant.pre
    def cannot_modify_if_discontinued(self):
        if self.status == "discontinued":
            raise ValidationError({"_entity": ["Cannot modify a discontinued product"]})

    @invariant.post
    def price_must_not_be_negative(self):
        if self.price < 0:
            raise ValidationError({"price": ["Price must not be negative"]})


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Warehouse)
    test_domain.register(Product)
    test_domain.register(StrictProduct)
    test_domain.init(traverse=False)


class TestEntityStructure:
    def test_base_entity_cannot_be_instantiated(self):
        with pytest.raises(NotSupportedError) as exc:
            Entity()
        assert "cannot be instantiated" in str(exc.value)

    def test_entity_has_container_fields(self):
        from protean.utils.reflection import _FIELDS

        cf = getattr(Product, _FIELDS, {})
        assert "id" in cf
        assert "name" in cf
        assert "price" in cf
        assert "quantity" in cf

    def test_entity_tracks_id_field(self):
        from protean.utils.reflection import _ID_FIELD_NAME

        assert getattr(Product, _ID_FIELD_NAME) == "id"


class TestEntityInitialization:
    def test_successful_creation(self):
        product = Product(name="Widget", price=10.0, quantity=5)
        assert product.name == "Widget"
        assert product.price == 10.0
        assert product.quantity == 5
        assert product.id is not None

    def test_initialized_flag_is_true(self):
        product = Product(name="Widget", price=10.0)
        assert product._initialized is True

    def test_default_values_applied(self):
        product = Product(name="Widget", price=10.0)
        assert product.quantity == 0

    def test_explicit_id(self):
        uid = str(uuid4())
        product = Product(id=uid, name="Widget", price=10.0)
        assert product.id == uid

    def test_individuality(self):
        p1 = Product(name="Widget", price=10.0)
        p2 = Product(name="Gadget", price=20.0)
        assert p1.name == "Widget"
        assert p2.name == "Gadget"
        assert p1.id != p2.id

    def test_positional_dict_raises(self):
        with pytest.raises(TypeError) as exc:
            Product({"name": "Widget", "price": 10.0, "quantity": 3})
        assert str(exc.value) == (
            "Product takes keyword arguments only. "
            "Build it from a dict of values as Product(**(template | {...}))."
        )

    def test_positional_list_raises(self):
        with pytest.raises(TypeError) as exc:
            Product(["Widget", 10.0, 3])
        assert str(exc.value) == (
            "Product takes keyword arguments only. "
            "Build it from a dict of values as Product(**(template | {...}))."
        )

    def test_extra_fields_rejected(self):
        with pytest.raises(ValidationError):
            Product(name="Widget", price=10.0, unknown_field="bad")


class TestEntityValidation:
    def test_field_constraint_on_init(self):
        with pytest.raises(ValidationError):
            Product(name="Widget", price=-1.0)

    def test_max_length_constraint(self):
        with pytest.raises(ValidationError):
            Product(name="X" * 51, price=10.0)

    def test_type_coercion_or_rejection(self):
        with pytest.raises(ValidationError):
            Product(name="Widget", price="not_a_number")

    def test_post_invariant_waits_for_the_aggregate(self):
        # A price of zero passes ge=0 and fails the post-invariant.
        product = Product(name="Widget", price=0.0)
        assert product.price == 0.0

        with pytest.raises(ValidationError) as exc_info:
            Warehouse(name="North", products=[product])
        assert exc_info.value.messages == {"price": ["Price must be positive"]}


class TestEntityMutation:
    def test_mutate_field(self):
        product = Product(name="Widget", price=10.0)
        product.name = "Gadget"
        assert product.name == "Gadget"

    def test_mutation_validates_assignment(self):
        product = Product(name="Widget", price=10.0)
        with pytest.raises(ValidationError):
            product.price = -5.0

    def test_mutation_type_check(self):
        product = Product(name="Widget", price=10.0)
        with pytest.raises(ValidationError):
            product.quantity = "not_a_number"

    def test_post_invariant_on_mutation(self):
        product = Product(name="Widget", price=10.0)
        Warehouse(name="North", products=[product])

        with pytest.raises(ValidationError) as exc_info:
            # A price of zero passes ge=0 and fails the post-invariant.
            product.price = 0.0
        assert exc_info.value.messages == {"price": ["Price must be positive"]}
        assert product.price == 10.0

    def test_pre_invariant_on_mutation(self):
        sp = StrictProduct(name="Widget", price=10.0)
        Warehouse(name="North", strict_products=[sp])
        sp.status = "discontinued"

        with pytest.raises(ValidationError) as exc_info:
            sp.price = 20.0
        assert exc_info.value.messages == {
            "_entity": ["Cannot modify a discontinued product"]
        }
        assert sp.price == 10.0


class TestEntityState:
    def test_new_entity_is_new(self):
        product = Product(name="Widget", price=10.0)
        assert product.state_.is_new is True
        assert product.state_.is_changed is False
        assert product.state_.is_persisted is False
        assert product.state_.is_destroyed is False

    def test_initialized_with_default_values(self):
        product = Product(name="Widget", price=10.0)
        assert product._initialized is True
        assert product.quantity == 0

    def test_an_entity_saved_with_its_aggregate_is_persisted(self):
        product = Product(name="Widget", price=10.0)
        warehouse = Warehouse(name="North", products=[product])
        current_domain.repository_for(Warehouse).add(warehouse)
        assert product.state_.is_new is False
        assert product.state_.is_persisted is True

    def test_new_entity_not_marked_changed_on_mutation(self):
        product = Product(name="Widget", price=10.0)
        assert product.state_.is_changed is False
        product.quantity = 5
        assert product.state_.is_changed is False

    def test_persisted_entity_marked_changed_on_mutation(self):
        product = Product(name="Widget", price=10.0)
        warehouse = Warehouse(name="North", products=[product])
        current_domain.repository_for(Warehouse).add(warehouse)
        assert product.state_.is_changed is False

        product.quantity = 5
        assert product.state_.is_changed is True

    def test_an_entity_removed_and_saved_is_destroyed(self):
        product = Product(name="Widget", price=10.0)
        warehouse = Warehouse(name="North", products=[product])
        repository = current_domain.repository_for(Warehouse)
        repository.add(warehouse)

        warehouse.products.remove(product)
        repository.add(warehouse)

        assert product.state_.is_destroyed is True

    def test_a_loaded_entity_is_persisted_and_unchanged(self):
        warehouse = Warehouse(
            name="North", products=[Product(name="Widget", price=10.0)]
        )
        repository = current_domain.repository_for(Warehouse)
        repository.add(warehouse)

        product = repository.get(warehouse.id).products[0]

        assert product.state_.is_new is False
        assert product.state_.is_persisted is True
        assert product.state_.is_changed is False
        assert product.state_.is_destroyed is False

    def test_mark_retrieved_makes_a_new_entity_persisted(self):
        product = Product(name="Widget", price=10.0)

        product.state_.mark_retrieved()

        assert product.state_.is_new is False
        assert product.state_.is_persisted is True
        assert product.state_.is_changed is False
        assert product.state_.is_destroyed is False

    def test_mark_retrieved_makes_an_edited_entity_unchanged(self):
        product = Product(name="Widget", price=10.0)
        warehouse = Warehouse(name="North", products=[product])
        current_domain.repository_for(Warehouse).add(warehouse)
        product.quantity = 5
        assert product.state_.is_changed is True

        product.state_.mark_retrieved()

        assert product.state_.is_persisted is True
        assert product.state_.is_changed is False

    @pytest.mark.parametrize(
        "name", ["mark_new", "mark_saved", "mark_changed", "mark_destroyed"]
    )
    def test_application_code_cannot_set_a_flag(self, name):
        product = Product(name="Widget", price=10.0)

        with pytest.raises(AttributeError, match=name):
            getattr(product.state_, name)

        assert product.state_.is_new is True
        assert product.state_.is_changed is False
        assert product.state_.is_destroyed is False


class TestEntityEquality:
    def test_same_id_equal(self):
        uid = str(uuid4())
        p1 = Product(id=uid, name="one", price=10.0)
        p2 = Product(id=uid, name="two", price=20.0)
        assert p1 == p2

    def test_different_id_not_equal(self):
        p1 = Product(name="same", price=10.0)
        p2 = Product(name="same", price=10.0)
        # Each product gets its own auto-generated ID.
        assert p1 != p2

    def test_different_type_not_equal(self):
        uid = str(uuid4())
        p = Product(id=uid, name="test", price=10.0)
        sp = StrictProduct(id=uid, name="test", price=10.0)
        assert p != sp

    def test_hashable(self):
        uid = str(uuid4())
        p1 = Product(id=uid, name="test", price=10.0)
        p2 = Product(id=uid, name="test", price=10.0)
        assert hash(p1) == hash(p2)
        s = {p1, p2}
        assert len(s) == 1


class TestEntitySerialization:
    def test_to_dict(self):
        uid = str(uuid4())
        product = Product(id=uid, name="Widget", price=10.0, quantity=5)
        data = product.to_dict()
        assert data["id"] == uid
        assert data["name"] == "Widget"
        assert data["price"] == 10.0
        assert data["quantity"] == 5

    def test_to_dict_excludes_private_attrs(self):
        product = Product(name="Widget", price=10.0)
        data = product.to_dict()
        assert "_state" not in data
        assert "_root" not in data
        assert "_owner" not in data
        assert "_events" not in data
        assert "_initialized" not in data


class TestEntityInvariants:
    def test_post_invariants_discovered(self):
        product = Product(name="Widget", price=10.0)
        assert "price_must_be_positive" in product._invariants.get("post", {})

    def test_pre_and_post_invariants_discovered(self):
        sp = StrictProduct(name="Widget", price=10.0)
        assert "cannot_modify_if_discontinued" in sp._invariants.get("pre", {})
        assert "price_must_not_be_negative" in sp._invariants.get("post", {})
