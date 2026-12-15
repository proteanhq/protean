import pytest

from protean import Aggregate, Command, Entity, Event
from protean.fields import HasMany, HasOne, Identifier, Integer, String


class University(Aggregate):
    name: String(max_length=50)
    departments = HasMany("Department")


class CloseDepartment(Command, part_of=University):
    department_id: Integer()


class DepartmentClosed(Event, part_of=University):
    department_id: Integer()


class Department(Entity, part_of=University):
    name: String(max_length=50)
    dean = HasOne("Dean")


class Dean(Entity, part_of=Department):
    name: String(max_length=50)
    age: Integer(min_value=21)


class TestAggregateClusterAssignment:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(University)
        test_domain.register(CloseDepartment)
        test_domain.register(DepartmentClosed)
        test_domain.register(Department)
        test_domain.register(Dean)
        test_domain.init(traverse=False)

    def test_aggregate_cluster_assignment(self):
        assert University.meta_.aggregate_cluster == University
        assert Department.meta_.part_of == University
        assert Department.meta_.aggregate_cluster == University
        assert Dean.meta_.part_of == Department
        assert Dean.meta_.aggregate_cluster == University
        assert CloseDepartment.meta_.part_of == University
        assert CloseDepartment.meta_.aggregate_cluster == University
        assert DepartmentClosed.meta_.part_of == University
        assert DepartmentClosed.meta_.aggregate_cluster == University


class User(Aggregate, event_sourced=True):
    id: Identifier(identifier=True)
    email: String()
    name: String()


class Register(Command, part_of=User):
    user_id: Identifier(identifier=True)
    email: String()
    name: String()


class Registered(Event, part_of=User):
    id: Identifier()
    email: String()
    name: String()
    password_hash: String()


class TestEventSourcedAggregateClusterAssignment:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(User)
        test_domain.register(Register)
        test_domain.register(Registered)
        test_domain.init(traverse=False)

    def test_aggregate_cluster_assignment(self):
        assert User.meta_.aggregate_cluster == User
        assert Register.meta_.part_of == User
        assert Register.meta_.aggregate_cluster == User
        assert Registered.meta_.part_of == User
        assert Registered.meta_.aggregate_cluster == User
