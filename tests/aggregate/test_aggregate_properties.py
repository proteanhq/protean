from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest

from protean.exceptions import InvalidOperationError, ValidationError
from protean.fields.resolved import ResolvedField
from protean.utils.reflection import (
    _ID_FIELD_NAME,
    attributes,
    declared_fields,
    id_field,
)

from .elements import PersonAutoSSN, PersonExplicitID, Role, RoleClone, SubclassRole


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Role)
    test_domain.register(RoleClone)
    test_domain.register(SubclassRole)
    test_domain.register(PersonAutoSSN)
    test_domain.register(PersonExplicitID)
    test_domain.init(traverse=False)


class TestProperties:
    def test_conversion_of_aggregate_values_to_dict(self):
        current_time = datetime.now(UTC)
        role = Role(id=12, name="ADMIN", created_on=current_time)
        assert role.to_dict() == {
            "id": 12,
            "name": "ADMIN",
            "created_on": current_time.isoformat(),
            "_version": -1,
        }

    def test_repr_output_of_aggregate(self):
        role = Role(id=12, name="ADMIN")

        assert str(role) == "Role object (id: 12)"
        assert repr(role) == "<Role: Role object (id: 12)>"


class TestIdentity:
    def test_for_id_field_presence(self):
        assert hasattr(Role, _ID_FIELD_NAME)
        assert isinstance(id_field(Role), ResolvedField)
        assert id_field(Role).identifier is True

    def test_default_id_field_construction(self):
        assert "id" in declared_fields(Role)
        assert "id" in attributes(Role)

        assert isinstance(declared_fields(Role)["id"], ResolvedField)
        assert declared_fields(Role)["id"].identifier is True
        assert id_field(Role) == declared_fields(Role)["id"]

    def test_non_default_auto_id_field_construction(self):
        assert "id" not in declared_fields(PersonAutoSSN)
        assert "id" not in attributes(PersonAutoSSN)

        assert isinstance(declared_fields(PersonAutoSSN)["ssn"], ResolvedField)
        assert declared_fields(PersonAutoSSN)["ssn"].field_kind == "auto"
        assert id_field(PersonAutoSSN).field_name == "ssn"
        assert id_field(PersonAutoSSN) == declared_fields(PersonAutoSSN)["ssn"]

    def test_non_default_explicit_id_field_construction(self, test_domain):
        assert "id" not in declared_fields(PersonExplicitID)
        assert "id" not in attributes(PersonExplicitID)

        assert isinstance(declared_fields(PersonExplicitID)["ssn"], ResolvedField)
        assert declared_fields(PersonExplicitID)["ssn"].identifier is True
        assert id_field(PersonExplicitID).field_name == "ssn"
        assert id_field(PersonExplicitID) == declared_fields(PersonExplicitID)["ssn"]


class TestIdentityValues:
    def test_default_id_field_value(self):
        role = Role(name="ADMIN")
        assert role.id is not None

        try:
            uuid_obj = UUID(str(role.id))
        except ValueError:
            pytest.fail("ID is not valid UUID")

        assert str(uuid_obj) == role.id

    def test_that_ids_are_immutable(self):
        role = Role(id=12, name="ADMIN")

        with pytest.raises(InvalidOperationError):
            role.id = 13

    def test_non_default_auto_id_field_value(self):
        role = PersonAutoSSN(name="John Doe")
        assert role.ssn is not None

        try:
            uuid_obj = UUID(str(role.ssn))
        except ValueError:
            pytest.fail("SSN is not valid UUID")

        assert str(uuid_obj) == role.ssn

    def test_non_default_explicit_id_field_value(self):
        with pytest.raises(ValidationError):
            role = PersonExplicitID(name="John Doe")

        new_uuid = uuid4()
        role = PersonExplicitID(ssn=new_uuid, name="John Doe")
        assert role is not None
        assert role.ssn == str(new_uuid)

    def test_that_explicit_id_can_be_supplied_to_auto_id_field(self):
        new_uuid = uuid4()
        role = Role(id=new_uuid, name="ADMIN")
        assert role.id is not None
        # A native UUID supplied to the auto-injected id field is coerced to its
        # string form (ADR-0021), matching an explicitly-declared identifier.
        assert role.id == str(new_uuid)


class TestEquivalence:
    def test_that_two_entities_with_same_id_are_treated_as_equal(self):
        role1 = Role(id=12345, name="ADMIN1")
        role2 = Role(id=12346, name="ADMIN1")

        assert role1 != role2
        assert role2 != role1

        role3 = Role(id=12345, name="ADMIN1")
        assert role1 == role3
        assert role3 == role1

    def test_that_two_entities_of_different_types_are_different_even_with_same_id(self):
        role = Role(id=1, name="ADMIN")
        role_clone = RoleClone(id=1, name="ADMIN")

        assert role != role_clone
        assert role_clone != role

    def test_that_two_entities_of_inherited_types_are_different_even_with_same_id(self):
        role = Role(id=1, name="ADMIN")
        subclass_role = SubclassRole(id=1, name="ADMIN")

        assert role != subclass_role
        assert subclass_role != role

    def test_generated_aggregate_hash(self):
        hashed_id = hash(1)

        role = Role(id=1, name="ADMIN")
        assert hashed_id == hash(role)

    def test_that_two_aggregates_that_are_equal_have_equal_hash(self):
        role1 = Role(id=12345, name="ADMIN1")
        role2 = Role(id=12345, name="ADMIN1")

        assert hash(role1) == hash(role2)
