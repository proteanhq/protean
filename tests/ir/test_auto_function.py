import uuid

import jsonschema
import pytest

from protean import Aggregate, Domain
from protean.fields import auto
from protean.ir import SCHEMA_VERSION, load_schema
from protean.utils import fqn

pytestmark = pytest.mark.no_test_domain


def test_auto_fields_record_auto_kind_and_type_in_schema_valid_ir():
    class Customer(Aggregate):
        customer_id: uuid.UUID = auto(identifier=True)
        account_key: str = auto()

    domain = Domain(name="AutoIr", config={"identity_type": "uuid"})
    try:
        domain.register(Customer)
        domain.init(traverse=False)

        ir = domain.to_ir()
        fields = ir["clusters"][fqn(Customer)]["aggregate"]["fields"]

        assert fields["customer_id"]["kind"] == "auto"
        assert fields["customer_id"]["type"] == "UUID"
        assert fields["account_key"]["kind"] == "auto"
        assert fields["account_key"]["type"] == "String"
        assert ir["ir_version"] == SCHEMA_VERSION
        jsonschema.validate(ir, load_schema())
    finally:
        domain.close()
