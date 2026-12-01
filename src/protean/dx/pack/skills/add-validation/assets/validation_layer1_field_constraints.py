"""Enforce an Employee's rules with field constraints alone (layer 1).

Usage:
    emp = Employee(
        name="Jane Doe",
        age=30,
        department="ENGINEERING",
        salary=D("75000"),
        employee_code="EMP-1234",
    )
"""

from decimal import Decimal as D
from enum import Enum

from protean import Domain
from protean.exceptions import ValidationError
from protean.fields import Decimal, Integer, String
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


@domain.aggregate
class Employee:
    """An employee of the company."""

    name: String(required=True, min_length=2, max_length=100)
    age: Integer(required=True, min_value=18, max_value=120)
    department: String(required=True, max_length=15, choices=Department)
    salary: Decimal(precision=19, scale=4, required=True, min_value=D("0.01"))
    employee_code: String(
        required=True,
        max_length=8,
        identifier=True,
        validators=[employee_code_validator],
    )
    status: String(max_length=10, default="active")
    notes: String(max_length=500)


if __name__ == "__main__":
    domain.init(traverse=False)
    with domain.domain_context():
        emp = Employee(
            name="Jane Doe",
            age=30,
            department="ENGINEERING",
            salary=D("75000"),
            employee_code="EMP-1234",
        )
        print(f"Employee: {emp.name}, Dept: {emp.department}")
        print(f"Status default: {emp.status}")

        try:
            Employee(
                age=25, department="SALES", salary=D("50000"), employee_code="EMP-0001"
            )
        except ValidationError as e:
            print(f"Missing name: {e}")

        try:
            Employee(
                name="Too Young",
                age=15,
                department="HR",
                salary=D("30000"),
                employee_code="EMP-0002",
            )
        except ValidationError as e:
            print(f"Age too low: {e}")

        try:
            Employee(
                name="Bad Dept",
                age=25,
                department="FINANCE",
                salary=D("50000"),
                employee_code="EMP-0003",
            )
        except ValidationError as e:
            print(f"Bad department: {e}")

        try:
            Employee(
                name="Bad Code",
                age=25,
                department="SALES",
                salary=D("50000"),
                employee_code="INVALID",
            )
        except ValidationError as e:
            print(f"Bad code: {e}")
