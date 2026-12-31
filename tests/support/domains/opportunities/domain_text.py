"""A domain that writes raw SQL, for the --opportunities CLI tests. No test calls the functions."""

from typing import TYPE_CHECKING

from sqlalchemy import text

from protean import Aggregate, Domain

domain = Domain(name="OPP_TEXT")

# The opportunity detector reports the old field call from the source alone. The call
# never runs, because `protean.fields` exports no `String`.
if TYPE_CHECKING:
    from protean.fields import String

    class Report(Aggregate):
        name = String()


def count_reports(session):
    return session.execute(text("SELECT count(*) FROM report"))


def unnamed_reports(session):
    return session.execute(text("SELECT * FROM report WHERE name IS NULL"))
