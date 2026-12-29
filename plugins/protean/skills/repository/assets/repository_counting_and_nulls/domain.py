"""Count tickets and filter on unset fields in a custom repository.

Usage:
    repo = domain.repository_for(Ticket)
    open_tickets = repo.open_count()
    unassigned = repo.unassigned()
"""

from protean import Aggregate, Domain, Index, Repository
from protean.fields import auto, field

domain = Domain()


class Ticket(Aggregate, indexes=[Index("status"), Index("assignee")]):
    """A customer's request for help from support staff.

    An unset `assignee` means that nobody has taken the ticket.
    """

    ticket_id: str = auto(identifier=True)
    subject: str = field(max_length=200)
    status: str = field(max_length=20, default="open")
    assignee: str | None = field(max_length=80, default=None)

    def assign_to(self, agent: str):
        self.assignee = agent

    def close(self):
        self.status = "closed"


class TicketRepository(Repository, part_of=Ticket):
    """Read queries over tickets."""

    def count_by_status(self, status: str) -> int:
        return self.query.filter(status=status).count()

    def open_count(self) -> int:
        return self.query.filter(status="open").count()

    def unassigned(self):
        return self.query.filter(assignee__isnull=True).all(with_total=False).items

    def assigned(self):
        return self.query.filter(assignee__isnull=False).all(with_total=False).items

    def unassigned_count(self) -> int:
        return self.query.filter(assignee__isnull=True).count()


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        repo = domain.repository_for(Ticket)

        repo.add(Ticket(ticket_id="T-1", subject="Login fails", status="open"))
        repo.add(
            Ticket(
                ticket_id="T-2", subject="Slow page", status="open", assignee="alice"
            )
        )
        repo.add(
            Ticket(ticket_id="T-3", subject="Typo", status="closed", assignee="bob")
        )
        repo.add(Ticket(ticket_id="T-4", subject="Crash", status="open"))

        print("open:", repo.open_count())
        print("closed:", repo.count_by_status("closed"))
        print("unassigned:", len(repo.unassigned()))
        print("assigned:", len(repo.assigned()))
        print("unassigned_count:", repo.unassigned_count())
