"""Enforce an Employee's rules with field constraints alone (layer 1).

Usage:
    emp = Employee(
        name="Jane Doe",
        age=30,
        department=Department.ENGINEERING,
        salary=Decimal("75000"),
        employee_code="EMP-1234",
    )
"""

from decimal import Decimal
from enum import Enum

from protean import Aggregate, Domain
from protean.exceptions import ValidationError
from protean.fields import field
from protean.fields.validators import RegexValidator

domain = Domain()


class Department(Enum):
    ENGINEERING = "ENGINEERING"
    MARKETING = "MARKETING"
    SALES = "SALES"
    HR = "HR"


employee_code_validator = RegexValidator(
    regex=r"^EMP-\d{4}$",
    message="Employee code must be in format EMP-NNNN",
)


class Employee(Aggregate):
    """An employee of the company."""

    name: str = field(min_length=2, max_length=100)
    age: int = field(min_value=18, max_value=120)
    department: Department
    salary: Decimal = field(precision=19, scale=4, min_value=Decimal("0.01"))
    employee_code: str = field(
        identifier=True, max_length=8, validators=[employee_code_validator]
    )
    status: str = field(max_length=10, default="active")
    notes: str | None = field(max_length=500, default=None)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        emp = Employee(
            name="Jane Doe",
            age=30,
            department=Department.ENGINEERING,
            salary=Decimal("75000"),
            employee_code="EMP-1234",
        )
        print(f"Employee: {emp.name}, Dept: {emp.department.value}")
        print(f"Status default: {emp.status}")

        try:
            Employee(
                age=25,
                department=Department.SALES,
                salary=Decimal("50000"),
                employee_code="EMP-0001",
            )
        except ValidationError as e:
            print(f"Missing name: {e}")

        try:
            Employee(
                name="Too Young",
                age=15,
                department=Department.HR,
                salary=Decimal("30000"),
                employee_code="EMP-0002",
            )
        except ValidationError as e:
            print(f"Age too low: {e}")

        try:
            Employee(
                name="Bad Dept",
                age=25,
                department="FINANCE",
                salary=Decimal("50000"),
                employee_code="EMP-0003",
            )
        except ValidationError as e:
            print(f"Bad department: {e}")

        try:
            Employee(
                name="Bad Code",
                age=25,
                department=Department.SALES,
                salary=Decimal("50000"),
                employee_code="INVALID",
            )
        except ValidationError as e:
            print(f"Bad code: {e}")
