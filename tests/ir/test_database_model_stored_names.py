"""The ``stored_names`` key of a database model entry in the IR."""

from collections.abc import Iterator

import pytest
from jsonschema import ValidationError, validate

from protean import Aggregate, DatabaseModel, Domain, ValueObject
from protean.fields import String
from protean.fields import ValueObject as ValueObjectField
from protean.infra.registry import databases
from protean.ir import load_schema
from protean.ir.builder import IRBuilder


def _model_entry(ir: dict, name: str) -> dict:
    entries = [
        model
        for cluster in ir["clusters"].values()
        for model in cluster["database_models"].values()
        if model["name"] == name
    ]
    assert len(entries) == 1
    return entries[0]


def _renaming_domain() -> Domain:
    domain = Domain(name="StoredNames", root_path=".")

    class Customer(Aggregate, domain=domain):
        name = String(max_length=50)

    class CustomerModel(
        DatabaseModel, part_of=Customer, database_type="memory", domain=domain
    ):
        name = "full_name"

    domain.init(traverse=False)
    return domain


def _plain_domain() -> Domain:
    domain = Domain(name="NoRenames", root_path=".")

    class Customer(Aggregate, domain=domain):
        name = String(max_length=50)

    class CustomerModel(DatabaseModel, part_of=Customer, domain=domain):
        pass

    domain.init(traverse=False)
    return domain


def _value_object_domain() -> Domain:
    domain = Domain(name="ValueObjectNames", root_path=".")

    class Address(ValueObject, domain=domain):
        street = String(max_length=50, referenced_as="strt")
        city = String(max_length=50)

    class Shop(Aggregate, domain=domain):
        address = ValueObjectField(Address)

    class ShopModel(DatabaseModel, part_of=Shop, domain=domain):
        pass

    domain.init(traverse=False)
    return domain


@pytest.mark.no_test_domain
class TestStoredNamesInTheIR:
    def test_a_rename_is_recorded(self):
        ir = IRBuilder(_renaming_domain()).build()

        entry = _model_entry(ir, "CustomerModel")
        assert entry["stored_names"] == {"name": "full_name"}
        validate(instance=ir, schema=load_schema())

    def test_a_model_with_no_rename_has_no_key(self):
        ir = IRBuilder(_plain_domain()).build()

        assert "stored_names" not in _model_entry(ir, "CustomerModel")

    def test_a_value_object_referenced_as_is_recorded(self):
        ir = IRBuilder(_value_object_domain()).build()

        entry = _model_entry(ir, "ShopModel")
        assert entry["stored_names"] == {"address__street": "strt"}
        validate(instance=ir, schema=load_schema())

    def test_the_schema_refuses_an_empty_map(self):
        ir = IRBuilder(_renaming_domain()).build()
        _model_entry(ir, "CustomerModel")["stored_names"] = {}

        with pytest.raises(ValidationError):
            validate(instance=ir, schema=load_schema())


@pytest.fixture
def uninstalled_adapter() -> Iterator[None]:
    """Register an adapter whose class path fails to import."""
    databases._discover_plugins()
    databases.register("uninstalled", "tests.no_such_module.UninstalledDatabase")
    yield
    del databases._paths["uninstalled"]


@pytest.mark.no_test_domain
@pytest.mark.usefixtures("uninstalled_adapter")
def test_a_model_for_an_adapter_that_fails_to_load_has_no_key():
    domain = Domain(name="Uninstalled", root_path=".")

    class Customer(Aggregate, domain=domain):
        name = String(max_length=50)

    class CustomerModel(
        DatabaseModel, part_of=Customer, database_type="uninstalled", domain=domain
    ):
        pass

    domain._initialize()
    ir = IRBuilder(domain).build()

    assert "stored_names" not in _model_entry(ir, "CustomerModel")
