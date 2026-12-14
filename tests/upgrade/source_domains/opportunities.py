from sqlalchemy import text

from protean import Domain
from protean.fields import String

domain = Domain(name="Opp")


@domain.aggregate
class Job:
    status = String(choices=["pending", "processing", "done", "failed"])


def legacy(session):
    return session.execute(text("SELECT 1"))
