"""Keep the Ticket rules in the command handler, before the move into the aggregate.

The handler checks the state, sets the fields and computes the new priority. Ticket is
an anemic aggregate: it holds data and no behaviour. move_logic_ticket_after/domain.py shows
the move.
"""

from datetime import UTC, datetime

from protean import Aggregate, Command, CommandHandler, Domain, handle
from protean.fields import field

domain = Domain()


class Ticket(Aggregate):
    """A support request."""

    title: str = field(max_length=200)
    description: str | None = field(max_length=2000, default=None)
    status: str = field(max_length=20, default="OPEN")
    priority: int = field(min_value=1, max_value=5, default=1)
    assignee_id: str | None = field(max_length=36, default=None)
    resolution: str | None = field(max_length=500, default=None)
    closed_at: datetime | None = None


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

        if ticket.status == "CLOSED":
            raise ValueError("Cannot assign a closed ticket")

        ticket.assignee_id = command.assignee_id
        ticket.status = "ASSIGNED"

        domain.repository_for(Ticket).add(ticket)

    @handle(CloseTicket)
    def close_ticket(self, command: CloseTicket) -> None:
        ticket = domain.repository_for(Ticket).get(command.ticket_id)

        if ticket.status == "CLOSED":
            raise ValueError("Already closed")
        if ticket.status == "OPEN":
            raise ValueError("Must be assigned before closing")

        ticket.status = "CLOSED"
        ticket.resolution = command.resolution
        ticket.closed_at = datetime.now(UTC)

        domain.repository_for(Ticket).add(ticket)

    @handle(EscalateTicket)
    def escalate_ticket(self, command: EscalateTicket) -> None:
        ticket = domain.repository_for(Ticket).get(command.ticket_id)

        if ticket.priority >= 5:
            raise ValueError("Already at maximum priority")

        ticket.priority = min(ticket.priority + 1, 5)

        domain.repository_for(Ticket).add(ticket)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        ticket = Ticket(title="Bug in login", priority=2)
        domain.repository_for(Ticket).add(ticket)
