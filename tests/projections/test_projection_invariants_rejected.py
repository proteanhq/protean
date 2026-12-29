"""A projection with an ``@invariant`` method raises ``IncorrectUsageError``.

Invariants run only on aggregates, entities, value objects and domain
services.
"""

import pytest

from protean import Projection
from protean.core.entity import invariant
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import auto, field
from protean.fields.validators import MinLengthValidator


class NameMustBeSet:
    @invariant.post
    def name_must_be_set(self):
        if not self.name:
            raise ValidationError({"name": ["is required"]})


class ProductInventory(Projection):
    product_id: str = auto(identifier=True)
    name: str | None = field(validators=[MinLengthValidator(3)], default=None)


def test_a_post_invariant_on_a_projection_raises_at_class_creation():
    with pytest.raises(
        IncorrectUsageError, match="`ProductInventory`.*`name_is_set`"
    ) as exc:

        class ProductInventory(Projection):
            product_id: str = auto(identifier=True)
            name: str | None = None

            @invariant.post
            def name_is_set(self):
                if not self.name:
                    raise ValidationError({"name": ["is required"]})

    assert str(exc.value).startswith("Projection `ProductInventory` declares invariant")


def test_a_pre_invariant_on_a_projection_raises_at_class_creation():
    with pytest.raises(IncorrectUsageError, match="`ProductInventory`.*`name_is_set`"):

        class ProductInventory(Projection):
            product_id: str = auto(identifier=True)
            name: str | None = None

            @invariant.pre
            def name_is_set(self):
                pass


def test_an_invariant_inherited_from_a_mixin_raises_and_names_the_subclass():
    with pytest.raises(
        IncorrectUsageError, match="`ProductInventory`.*`name_must_be_set`"
    ):

        class ProductInventory(NameMustBeSet, Projection):
            product_id: str = auto(identifier=True)
            name: str | None = None


def test_an_invariant_inherited_from_a_mixin_raises_before_registration(
    test_domain,
):
    with pytest.raises(
        IncorrectUsageError, match="`ProductInventory`.*`name_must_be_set`"
    ) as exc:

        class ProductInventory(NameMustBeSet, Projection):
            product_id: str = auto(identifier=True)
            name: str | None = None

    assert "validators=" not in str(exc.value)
    assert test_domain.registry.projections == {}


def test_a_subclassed_projection_raises_at_class_definition():
    with pytest.raises(IncorrectUsageError, match="`ProductInventory`.*`name_is_set`"):

        class ProductInventory(Projection):
            product_id: str = auto(identifier=True)
            name: str | None = None

            @invariant.post
            def name_is_set(self):
                pass


def test_the_message_leaves_out_the_command_and_event_hint():
    with pytest.raises(IncorrectUsageError) as exc:

        class ProductInventory(Projection):
            product_id: str = auto(identifier=True)

            @invariant.post
            def name_is_set(self):
                pass

    assert str(exc.value) == (
        "Projection `ProductInventory` declares invariant `name_is_set`, but "
        "invariants run only on aggregates, entities, value objects and domain "
        "services."
    )


def test_a_projection_with_a_field_validator_registers_and_validates(test_domain):
    test_domain.register(ProductInventory)

    test_domain.init(traverse=False)

    assert ProductInventory(product_id="1", name="Pen").name == "Pen"

    with pytest.raises(ValidationError) as exc:
        ProductInventory(product_id="1", name="Pe")

    assert exc.value.messages == {"name": ["value has less than 3 characters"]}
