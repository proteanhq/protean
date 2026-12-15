from sqlalchemy import text

from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="Opp")


class Job(Aggregate, domain=domain):
    status = String(choices=["pending", "processing", "done", "failed"])


def legacy(session):
    return session.execute(text("SELECT 1"))
