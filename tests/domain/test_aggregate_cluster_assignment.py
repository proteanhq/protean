import pytest

from protean import Aggregate, Command, Entity, Event
from protean.fields import auto, field


class University(Aggregate):
    name: str | None = field(max_length=50, default=None)
    departments: list["Department"] = field(default_factory=list)


class CloseDepartment(Command, part_of=University):
    department_id: int | None = None


class DepartmentClosed(Event, part_of=University):
    department_id: int | None = None


class Department(Entity, part_of=University):
    name: str | None = field(max_length=50, default=None)
    dean: "Dean | None" = None


class Dean(Entity, part_of=Department):
    name: str | None = field(max_length=50, default=None)
    age: int | None = field(min_value=21, default=None)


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
    id: str = auto(identifier=True)
    email: str | None = None
    name: str | None = None


class Register(Command, part_of=User):
    user_id: str = field(identifier=True)
    email: str | None = None
    name: str | None = None


class Registered(Event, part_of=User):
    id: str | None = None
    email: str | None = None
    name: str | None = None
    password_hash: str | None = None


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
