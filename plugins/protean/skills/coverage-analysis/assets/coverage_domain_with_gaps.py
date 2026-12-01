"""Issue tracker domain with each kind of testable element, for coverage analysis."""

from protean import Domain, current_domain, handle, invariant
from protean.exceptions import ObjectNotFoundError, ValidationError
from protean.fields import Identifier, String, Text, ValueObject

domain = Domain(__name__)

# Both run in-process. The event handler receives TicketCreated when the ticket's unit
# of work commits. RecordNotification reaches its handler as soon as it is issued.
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


@domain.value_object
class Priority:
    """The urgency of a ticket."""

    level: String(max_length=10, default="low")

    def escalate(self):
        levels = ["low", "medium", "high", "critical"]
        current_idx = levels.index(self.level)
        if current_idx >= len(levels) - 1:
            raise ValueError(f"Cannot escalate beyond '{self.level}'")
        return Priority(level=levels[current_idx + 1])


@domain.event(part_of="Ticket")
class TicketCreated:
    """Raised when a ticket is created."""

    ticket_id: Identifier(required=True)
    title: String(required=True)
    priority_level: String(required=True)


@domain.event(part_of="Ticket")
class TicketAssigned:
    """Raised when a ticket is assigned."""

    ticket_id: Identifier(required=True)
    assignee: String(required=True)


@domain.event(part_of="Ticket")
class TicketClosed:
    """Raised when a ticket is closed."""

    ticket_id: Identifier(required=True)
    resolution: String(required=True)


@domain.aggregate
class Ticket:
    """A reported issue that is assigned and then closed."""

    title: String(required=True, max_length=200)
    description: Text()
    status: String(default="open")
    assignee: String(max_length=100)
    priority = ValueObject(Priority)

    @invariant.post
    def assigned_ticket_must_have_assignee(self):
        if self.status == "assigned" and not self.assignee:
            raise ValidationError(
                {"_entity": ["Assigned tickets must have an assignee"]}
            )

    @classmethod
    def create(cls, title, description="", priority_level="low"):
        ticket = cls(
            title=title,
            description=description,
            priority=Priority(level=priority_level),
        )
        ticket.raise_(
            TicketCreated(
                ticket_id=ticket.id,
                title=ticket.title,
                priority_level=priority_level,
            )
        )
        return ticket

    def assign(self, assignee):
        if self.status == "closed":
            raise ValueError("Cannot assign a closed ticket")
        self.assignee = assignee
        self.status = "assigned"
        self.raise_(
            TicketAssigned(
                ticket_id=self.id,
                assignee=assignee,
            )
        )

    def close(self, resolution):
        if self.status == "open":
            raise ValueError("Cannot close an unassigned ticket")
        self.status = "closed"
        self.raise_(
            TicketClosed(
                ticket_id=self.id,
                resolution=resolution,
            )
        )

    def escalate_priority(self):
        self.priority = self.priority.escalate()


@domain.aggregate
class NotificationLog:
    """One notification entry per created ticket, keyed by the ticket id."""

    ticket_id: Identifier(identifier=True)
    message: String(required=True, max_length=500)


@domain.command(part_of="Ticket")
class CreateTicket:
    """A request to create a ticket."""

    title: String(required=True, max_length=200)
    description: Text()
    priority_level: String(max_length=10, default="low")


@domain.command(part_of="NotificationLog")
class RecordNotification:
    """A request to record the notification for one created ticket."""

    ticket_id: Identifier(required=True)
    message: String(required=True, max_length=500)


@domain.command_handler(part_of=Ticket)
class TicketCommandHandler:
    """Handles the commands that change a Ticket."""

    @handle(CreateTicket)
    def handle_create(self, command: CreateTicket):
        ticket = Ticket.create(
            title=command.title,
            description=command.description,
            priority_level=command.priority_level,
        )
        domain.repository_for(Ticket).add(ticket)
        return ticket.id


@domain.command_handler(part_of=NotificationLog)
class NotificationLogCommandHandler:
    """Handles the commands that change a NotificationLog."""

    @handle(RecordNotification)
    def record_notification(self, command: RecordNotification):
        repo = current_domain.repository_for(NotificationLog)
        try:
            repo.get(command.ticket_id)
        except ObjectNotFoundError:
            repo.add(
                NotificationLog(ticket_id=command.ticket_id, message=command.message)
            )
        else:
            # The entry already exists. A redelivered TicketCreated reissues
            # RecordNotification, and adding again would log it twice.
            return


@domain.event_handler(part_of=Ticket)
class TicketNotificationHandler:
    """Asks NotificationLog to record each created ticket."""

    @handle(TicketCreated)
    def on_ticket_created(self, event: TicketCreated):
        current_domain.process(
            RecordNotification(
                ticket_id=event.ticket_id,
                message=f"New ticket: {event.title} (priority: {event.priority_level})",
            )
        )
