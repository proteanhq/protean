"""A domain that writes raw SQL, for the --opportunities CLI tests.

It calls ``sqlalchemy.text(...)`` in two places that the query API covers. The
opportunity detector reads only the source of these functions. No test calls
them.
"""

from sqlalchemy import text

from protean import Aggregate, Domain
from protean.fields import String

domain = Domain(name="OPP_TEXT")


class Report(Aggregate):
    name = String()


def count_reports(session):
    return session.execute(text("SELECT count(*) FROM report"))


def unnamed_reports(session):
    return session.execute(text("SELECT * FROM report WHERE name IS NULL"))
