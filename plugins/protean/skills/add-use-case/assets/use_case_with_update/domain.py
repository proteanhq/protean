"""Record each Ticket assignment in an audit log."""

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    current_domain,
    handle,
)
from protean.exceptions import ObjectNotFoundError
from protean.fields import Identifier, String

domain = Domain()

# Run the event handler and the audit command in-process, with no server.
# TicketAssigned reaches its handler at the commit of the ticket's unit of work.
# RecordAudit reaches its handler as soon as it is issued.
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


class TicketCreated(Event, part_of="Ticket"):
    """A support ticket was opened."""

    ticket_id: Identifier(required=True)
    title: String(required=True)
    reporter: String(required=True)


class TicketAssigned(Event, part_of="Ticket"):
    """A ticket was assigned to a support agent."""

    ticket_id: Identifier(required=True)
    assignee: String(required=True)


class Ticket(Aggregate):
    """A customer's support request."""

    title: String(required=True, max_length=200)
    reporter: String(required=True, max_length=100)
    assignee: String(max_length=100)
    status: String(default="open")

    @classmethod
    def create(cls, title, reporter):
        ticket = cls(title=title, reporter=reporter)
        ticket.raise_(
            TicketCreated(
                ticket_id=ticket.id,
                title=ticket.title,
                reporter=ticket.reporter,
            )
        )
        return ticket

    def assign(self, assignee):
        self.assignee = assignee
        self.status = "assigned"
        self.raise_(
            TicketAssigned(
                ticket_id=self.id,
                assignee=assignee,
            )
        )


class CreateTicket(Command, part_of="Ticket"):
    """A request to open a support ticket."""

    title: String(required=True, max_length=200)
    reporter: String(required=True, max_length=100)


class AssignTicket(Command, part_of="Ticket"):
    """A request to assign a ticket to a support agent."""

    ticket_id: Identifier(required=True)
    assignee: String(required=True, max_length=100)


class TicketCommandHandler(CommandHandler, part_of=Ticket):
    """Handles the commands that change a Ticket."""

    @handle(CreateTicket)
    def handle_create(self, command: CreateTicket):
        ticket = Ticket.create(title=command.title, reporter=command.reporter)
        domain.repository_for(Ticket).add(ticket)

    @handle(AssignTicket)
    def handle_assign(self, command: AssignTicket):
        ticket = domain.repository_for(Ticket).get(command.ticket_id)
        ticket.assign(assignee=command.assignee)
        domain.repository_for(Ticket).add(ticket)


class AuditEntry(Aggregate):
    """One recorded action on a ticket."""

    entry_id: Identifier(identifier=True, max_length=255)
    ticket_id: Identifier(required=True)
    action: String(required=True, max_length=50)
    detail: String(max_length=500)


class RecordAudit(Command, part_of="AuditEntry"):
    """A request to record one audit entry, under the id of the audited event."""

    entry_id: Identifier(required=True)
    ticket_id: Identifier(required=True)
    action: String(required=True, max_length=50)
    detail: String(max_length=500)


class AuditCommandHandler(CommandHandler, part_of=AuditEntry):
    """Handles the commands that write an AuditEntry."""

    @handle(RecordAudit)
    def handle_record(self, command: RecordAudit):
        repo = current_domain.repository_for(AuditEntry)
        try:
            repo.get(command.entry_id)
        except ObjectNotFoundError:
            repo.add(
                AuditEntry(
                    entry_id=command.entry_id,
                    ticket_id=command.ticket_id,
                    action=command.action,
                    detail=command.detail,
                )
            )
        else:
            # Protean delivers an event at least once, so a repeat records nothing.
            return


class TicketAuditHandler(EventHandler, part_of=Ticket):
    """Records each ticket assignment in the audit log."""

    @handle(TicketAssigned)
    def on_ticket_assigned(self, event: TicketAssigned):
        current_domain.process(
            RecordAudit(
                entry_id=event._metadata.headers.id,
                ticket_id=event.ticket_id,
                action="assigned",
                detail=f"Assigned to {event.assignee}",
            )
        )


domain.init()
