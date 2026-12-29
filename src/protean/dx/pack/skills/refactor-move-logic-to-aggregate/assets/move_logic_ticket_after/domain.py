"""Move each Ticket rule from the command handler into an aggregate method.

Each handler loads the ticket, calls one method and saves the ticket. Each method
raises an event for its change. move_logic_ticket_before/domain.py shows the code before the
move.
"""

from datetime import UTC, datetime

from protean import Aggregate, Command, CommandHandler, Domain, Event, handle, invariant
from protean.fields import field

domain = Domain()


class TicketAssigned(Event, part_of="Ticket"):
    ticket_id: str
    assignee_id: str = field(max_length=36)


class TicketClosed(Event, part_of="Ticket"):
    ticket_id: str
    resolution: str = field(max_length=500)


class TicketEscalated(Event, part_of="Ticket"):
    ticket_id: str
    new_priority: int


class Ticket(Aggregate):
    """A support request."""

    title: str = field(max_length=200)
    description: str | None = field(max_length=2000, default=None)
    status: str = field(max_length=20, default="OPEN")
    priority: int = field(min_value=1, max_value=5, default=1)
    assignee_id: str | None = field(max_length=36, default=None)
    resolution: str | None = field(max_length=500, default=None)
    closed_at: datetime | None = None

    def assign(self, assignee_id: str) -> None:
        if self.status == "CLOSED":
            raise ValueError("Cannot assign a closed ticket")

        self.assignee_id = assignee_id
        self.status = "ASSIGNED"

        self.raise_(TicketAssigned(ticket_id=self.id, assignee_id=assignee_id))

    def close(self, resolution: str) -> None:
        if self.status == "CLOSED":
            raise ValueError("Already closed")
        if self.status == "OPEN":
            raise ValueError("Must be assigned before closing")

        self.status = "CLOSED"
        self.resolution = resolution
        self.closed_at = datetime.now(UTC)

        self.raise_(TicketClosed(ticket_id=self.id, resolution=resolution))

    def escalate(self) -> None:
        if self.priority >= 5:
            raise ValueError("Already at maximum priority")

        self.priority = min(self.priority + 1, 5)

        self.raise_(TicketEscalated(ticket_id=self.id, new_priority=self.priority))

    @invariant.post
    def assigned_ticket_must_have_assignee(self):
        if self.status == "ASSIGNED" and not self.assignee_id:
            from protean.exceptions import ValidationError

            raise ValidationError(
                {"assignee_id": ["Assigned ticket must have an assignee"]}
            )


class AssignTicket(Command, part_of="Ticket"):
    ticket_id: str = field(identifier=True, max_length=36)
    assignee_id: str = field(max_length=36)


class CloseTicket(Command, part_of="Ticket"):
    ticket_id: str = field(identifier=True, max_length=36)
    resolution: str = field(max_length=500)


class EscalateTicket(Command, part_of="Ticket"):
    ticket_id: str = field(identifier=True, max_length=36)


class TicketCommandHandler(CommandHandler, part_of=Ticket):
    @handle(AssignTicket)
    def assign_ticket(self, command: AssignTicket) -> None:
        ticket = domain.repository_for(Ticket).get(command.ticket_id)
        ticket.assign(assignee_id=command.assignee_id)
        domain.repository_for(Ticket).add(ticket)

    @handle(CloseTicket)
    def close_ticket(self, command: CloseTicket) -> None:
        ticket = domain.repository_for(Ticket).get(command.ticket_id)
        ticket.close(resolution=command.resolution)
        domain.repository_for(Ticket).add(ticket)

    @handle(EscalateTicket)
    def escalate_ticket(self, command: EscalateTicket) -> None:
        ticket = domain.repository_for(Ticket).get(command.ticket_id)
        ticket.escalate()
        domain.repository_for(Ticket).add(ticket)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        ticket = Ticket(title="Bug in login", priority=2)
        domain.repository_for(Ticket).add(ticket)
