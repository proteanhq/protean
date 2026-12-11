"""The repository saves the aggregate root before its children, and children before grandchildren.

This order matters on databases that check each foreign-key constraint at insert
time, such as MSSQL, MySQL with InnoDB, and SQLite with ``PRAGMA foreign_keys``.
``DAOCallRecorder`` wraps the root's
``_dao.save()`` and each child's ``_persist_child()``, so a test sees every
INSERT in order.
"""

from datetime import datetime
from functools import wraps

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.fields import DateTime, Float, HasMany, HasOne, Integer, Reference, String


class Order(BaseAggregate):
    placed_on: DateTime(default=datetime.now)
    line_items = HasMany("tests.repository.test_persistence_order.OrderItem")
    summary = HasOne("tests.repository.test_persistence_order.OrderSummary")


class OrderItem(BaseEntity):
    product: String(max_length=100)
    qty: Integer(default=1)
    order = Reference(Order)


class OrderSummary(BaseEntity):
    total: Float(default=0.0)
    order = Reference(Order)


class Company(BaseAggregate):
    name: String(max_length=100)
    departments = HasMany("tests.repository.test_persistence_order.Department")


class Department(BaseEntity):
    name: String(max_length=100)
    employees = HasMany("tests.repository.test_persistence_order.Employee")
    company = Reference(Company)


class Employee(BaseEntity):
    name: String(max_length=100)
    department = Reference(Department)


class Shipment(BaseAggregate):
    tracking_id: String(max_length=50)
    manifest = HasOne("tests.repository.test_persistence_order.Manifest")


class Manifest(BaseEntity):
    description: String(max_length=200, default="")
    parcels = HasMany("tests.repository.test_persistence_order.Parcel")
    shipment = Reference(Shipment)


class Parcel(BaseEntity):
    weight: Float(default=1.0)
    manifest = Reference(Manifest)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderItem, part_of=Order)
    test_domain.register(OrderSummary, part_of=Order)

    test_domain.register(Company)
    test_domain.register(Department, part_of=Company)
    test_domain.register(Employee, part_of=Department)

    test_domain.register(Shipment)
    test_domain.register(Manifest, part_of=Shipment)
    test_domain.register(Parcel, part_of=Manifest)

    test_domain.init(traverse=False)


class DAOCallRecorder:
    def __init__(self):
        # Each call is (operation, class name, item id).
        self.calls: list[tuple[str, str, str]] = []

    def wrap_dao_save(self, repo):
        original_save = repo._dao.save

        @wraps(original_save)
        def wrapper(item):
            self.calls.append(("save", item.__class__.__name__, str(item.id)))
            return original_save(item)

        repo._dao.save = wrapper

    def wrap_persist_child(self, repo):
        original_persist = repo._persist_child

        @wraps(original_persist)
        def wrapper(child_cls, item):
            self.calls.append(("save", child_cls.__name__, str(item.id)))
            return original_persist(child_cls, item)

        repo._persist_child = wrapper

    def wrap_remove_child(self, repo):
        original_remove = repo._remove_child

        @wraps(original_remove)
        def wrapper(child_cls, item):
            self.calls.append(("delete", child_cls.__name__, str(item.id)))
            return original_remove(child_cls, item)

        repo._remove_child = wrapper

    def install(self, repo):
        self.wrap_dao_save(repo)
        self.wrap_persist_child(repo)
        self.wrap_remove_child(repo)
        return self


class TestFlatPersistenceOrder:
    def test_new_aggregate_with_has_many_children(self, test_domain):
        item1 = OrderItem(product="Widget", qty=2)
        item2 = OrderItem(product="Gadget", qty=1)
        order = Order(line_items=[item1, item2])

        repo = test_domain.repository_for(Order)
        recorder = DAOCallRecorder().install(repo)
        repo.add(order)

        # The root and two children make three saves.
        assert len(recorder.calls) == 3
        assert recorder.calls[0] == ("save", "Order", str(order.id))
        child_names = {name for _, name, _ in recorder.calls[1:]}
        assert child_names == {"OrderItem"}

        retrieved = repo.get(order.id)
        assert len(retrieved.line_items) == 2

    def test_new_aggregate_with_has_one_child(self, test_domain):
        summary = OrderSummary(total=42.0)
        order = Order(summary=summary)

        repo = test_domain.repository_for(Order)
        recorder = DAOCallRecorder().install(repo)
        repo.add(order)

        # The root and one child make two saves.
        assert len(recorder.calls) == 2
        assert recorder.calls[0] == ("save", "Order", str(order.id))
        assert recorder.calls[1] == ("save", "OrderSummary", str(summary.id))

        retrieved = repo.get(order.id)
        assert retrieved.summary is not None
        assert retrieved.summary.total == 42.0

    def test_new_aggregate_with_both_has_many_and_has_one(self, test_domain):
        items = [OrderItem(product="A", qty=1), OrderItem(product="B", qty=2)]
        summary = OrderSummary(total=100.0)
        order = Order(line_items=items, summary=summary)

        repo = test_domain.repository_for(Order)
        recorder = DAOCallRecorder().install(repo)
        repo.add(order)

        # The root, two HasMany children and one HasOne child make four saves.
        assert len(recorder.calls) == 4
        assert recorder.calls[0] == ("save", "Order", str(order.id))
        child_names = {name for _, name, _ in recorder.calls[1:]}
        assert child_names == {"OrderItem", "OrderSummary"}

        retrieved = repo.get(order.id)
        assert len(retrieved.line_items) == 2
        assert retrieved.summary.total == 100.0


class TestNestedPersistenceOrder:
    def test_new_aggregate_with_nested_children(self, test_domain):
        emp1 = Employee(name="Alice")
        emp2 = Employee(name="Bob")
        dept = Department(name="Engineering", employees=[emp1, emp2])
        company = Company(name="Acme Corp", departments=[dept])

        repo = test_domain.repository_for(Company)
        recorder = DAOCallRecorder().install(repo)
        repo.add(company)

        # The root, one Department and two Employees make four saves.
        assert len(recorder.calls) == 4

        assert recorder.calls[0] == ("save", "Company", str(company.id))

        dept_idx = next(
            i for i, (_, name, _) in enumerate(recorder.calls) if name == "Department"
        )
        emp_indices = [
            i for i, (_, name, _) in enumerate(recorder.calls) if name == "Employee"
        ]
        assert dept_idx < min(emp_indices), (
            "Department must be persisted before any Employee"
        )

        retrieved = repo.get(company.id)
        assert len(retrieved.departments) == 1
        assert len(retrieved.departments[0].employees) == 2

    def test_new_aggregate_with_multiple_nested_branches(self, test_domain):
        dept1 = Department(
            name="Engineering",
            employees=[Employee(name="Alice"), Employee(name="Bob")],
        )
        dept2 = Department(
            name="Marketing",
            employees=[Employee(name="Charlie")],
        )
        company = Company(name="Acme Corp", departments=[dept1, dept2])

        repo = test_domain.repository_for(Company)
        recorder = DAOCallRecorder().install(repo)
        repo.add(company)

        # The root, two Departments and three Employees make six saves.
        assert len(recorder.calls) == 6

        assert recorder.calls[0] == ("save", "Company", str(company.id))

        dept_indices = [
            i for i, (_, name, _) in enumerate(recorder.calls) if name == "Department"
        ]
        emp_indices = [
            i for i, (_, name, _) in enumerate(recorder.calls) if name == "Employee"
        ]
        assert max(dept_indices) < min(emp_indices), (
            "All Department saves must complete before any Employee save"
        )

        retrieved = repo.get(company.id)
        assert len(retrieved.departments) == 2
        total_employees = sum(len(d.employees) for d in retrieved.departments)
        assert total_employees == 3

    def test_has_one_then_has_many_nesting(self, test_domain):
        parcels = [Parcel(weight=2.5), Parcel(weight=3.0)]
        manifest = Manifest(description="Fragile goods", parcels=parcels)
        shipment = Shipment(tracking_id="TRACK-001", manifest=manifest)

        repo = test_domain.repository_for(Shipment)
        recorder = DAOCallRecorder().install(repo)
        repo.add(shipment)

        # The root, one Manifest and two Parcels make four saves.
        assert len(recorder.calls) == 4

        assert recorder.calls[0] == ("save", "Shipment", str(shipment.id))

        manifest_idx = next(
            i for i, (_, name, _) in enumerate(recorder.calls) if name == "Manifest"
        )
        parcel_indices = [
            i for i, (_, name, _) in enumerate(recorder.calls) if name == "Parcel"
        ]
        for parcel_idx in parcel_indices:
            assert manifest_idx < parcel_idx, (
                f"Manifest (index {manifest_idx}) must be persisted before "
                f"Parcel (index {parcel_idx})"
            )

        retrieved = repo.get(shipment.id)
        assert retrieved.manifest is not None
        assert retrieved.manifest.description == "Fragile goods"
        assert len(retrieved.manifest.parcels) == 2


class TestAddChildrenToExistingAggregate:
    def test_add_nested_children_to_existing_aggregate(self, test_domain):
        company = Company(name="Startup Inc")
        test_domain.repository_for(Company).add(company)

        retrieved = test_domain.repository_for(Company).get(company.id)
        dept = Department(
            name="R&D", employees=[Employee(name="Dave"), Employee(name="Eve")]
        )
        retrieved.add_departments(dept)
        test_domain.repository_for(Company).add(retrieved)

        final = test_domain.repository_for(Company).get(company.id)
        assert len(final.departments) == 1
        assert len(final.departments[0].employees) == 2

    def test_add_grandchildren_to_existing_child(self, test_domain):
        dept = Department(name="Sales")
        company = Company(name="BigCo", departments=[dept])
        test_domain.repository_for(Company).add(company)

        retrieved = test_domain.repository_for(Company).get(company.id)
        retrieved.departments[0].add_employees(Employee(name="Frank"))
        retrieved.departments[0].add_employees(Employee(name="Grace"))
        test_domain.repository_for(Company).add(retrieved)

        final = test_domain.repository_for(Company).get(company.id)
        assert len(final.departments[0].employees) == 2
