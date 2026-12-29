"""Translate ERP employee events into commands that change an Employee."""

import logging

from protean import Aggregate, Command, CommandHandler, Domain, Subscriber, handle
from protean.exceptions import ObjectNotFoundError
from protean.fields import auto, field

domain = Domain()
domain.config["message_processing"] = "sync"
domain.config["command_processing"] = "sync"

logger = logging.getLogger(__name__)


class Employee(Aggregate):
    """An employee in the HR domain."""

    employee_id: str = auto(identifier=True)
    full_name: str = field(max_length=200)
    email: str = field(max_length=200)
    department: str | None = field(max_length=100, default=None)
    source: str = field(max_length=50, default="direct")


class OnboardEmployee(Command, part_of="Employee"):
    """A request to add an employee that the ERP hired."""

    employee_id: str
    full_name: str = field(max_length=200)
    email: str = field(max_length=200)
    department: str | None = field(max_length=100, default=None)
    source: str = field(max_length=50, default="erp")


class UpdateEmployeeDepartment(Command, part_of="Employee"):
    """A request to move an employee to another department."""

    employee_id: str
    department: str = field(max_length=100)


class EmployeeCommandHandler(CommandHandler, part_of=Employee):
    """Handles the commands that change an Employee."""

    @handle(OnboardEmployee)
    def handle_onboard(self, command: OnboardEmployee):
        repository = domain.repository_for(Employee)
        try:
            repository.get(command.employee_id)
        except ObjectNotFoundError:
            repository.add(
                Employee(
                    employee_id=command.employee_id,
                    full_name=command.full_name,
                    email=command.email,
                    department=command.department,
                    source=command.source,
                )
            )
        else:
            # The ERP can send a message twice, so a repeat changes nothing.
            return

    @handle(UpdateEmployeeDepartment)
    def handle_update_department(self, command: UpdateEmployeeDepartment):
        employee = domain.repository_for(Employee).get(command.employee_id)
        employee.department = command.department
        domain.repository_for(Employee).add(employee)


class ERPEmployeeSubscriber(Subscriber, stream="erp_employee_events"):
    """Translates ERP employee events into Employee commands."""

    def __call__(self, payload: dict) -> None:
        event_type = payload.get("eventType", "")

        if event_type == "employee.hired":
            self._handle_hired(payload["payload"])
        elif event_type == "employee.transferred":
            self._handle_transferred(payload["payload"])
        else:
            logger.warning("Unknown ERP event type: %s", event_type)

    def _handle_hired(self, data: dict) -> None:
        command = OnboardEmployee(
            employee_id=data["empId"],
            full_name=f"{data['firstName']} {data['lastName']}",
            email=data["emailAddr"],
            department=data.get("dept", ""),
            source="erp",
        )
        domain.process(command)

    def _handle_transferred(self, data: dict) -> None:
        command = UpdateEmployeeDepartment(
            employee_id=data["empId"],
            department=data["newDept"],
        )
        domain.process(command)


domain.init()
