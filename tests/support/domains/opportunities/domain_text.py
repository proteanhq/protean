"""A domain that writes raw SQL, for the --opportunities CLI tests. No test calls the functions."""

from sqlalchemy import text

from protean import Domain

domain = Domain(name="OPP_TEXT")


def count_reports(session):
    return session.execute(text("SELECT count(*) FROM report"))


def unnamed_reports(session):
    return session.execute(text("SELECT * FROM report WHERE name IS NULL"))
