from sqlalchemy import text

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Opp")


class Job(Aggregate, domain=domain):
    status: str | None = field(
        choices=["pending", "processing", "done", "failed"], default=None
    )


def legacy(session):
    return session.execute(text("SELECT 1"))
