"""Set options on projections through class keywords.

Usage:
    user = UserDirectory(
        user_id="USR-001", first_name="Alice",
        last_name="Smith", email="alice@example.com",
    )
    domain.repository_for(UserDirectory).add(user)
"""

from protean import DatabaseModel, Domain, Projection
from protean.fields import auto, field

domain = Domain()


class UserDirectory(Projection, order_by=("last_name",), limit=50):
    """A read model for looking up users."""

    user_id: str = field(identifier=True, max_length=36)
    first_name: str = field(max_length=50)
    last_name: str | None = field(max_length=50, default=None)
    email: str = field(max_length=254)


class UserDirectoryModel(
    DatabaseModel,
    part_of=UserDirectory,
    schema_name="user_directory_view",
):
    """Sets the table name for UserDirectory."""


class FullReport(Projection, limit=None):
    """A generated report."""

    report_id: str = field(identifier=True, max_length=36)
    title: str = field(max_length=200)
    row_count: int = 0


class BaseView(Projection, abstract=True):
    """The common base of the concrete views."""

    age: int = 0


class ConcreteView(BaseView):
    """A concrete view built on BaseView."""

    view_id: str = auto(identifier=True)
    name: str | None = field(max_length=100, default=None)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        user = UserDirectory(
            user_id="USR-001",
            first_name="Alice",
            last_name="Smith",
            email="alice@example.com",
        )
        domain.repository_for(UserDirectory).add(user)

        print(f"Schema: {UserDirectoryModel.meta_.schema_name}")
        print(f"Order by: {UserDirectory.meta_.order_by}")
        print(f"Limit: {UserDirectory.meta_.limit}")
        assert UserDirectoryModel.meta_.schema_name == "user_directory_view"
        assert UserDirectory.meta_.order_by == ("last_name",)
        assert UserDirectory.meta_.limit == 50

        print(f"FullReport limit: {FullReport.meta_.limit}")
        assert FullReport.meta_.limit is None

        print(f"BaseView abstract: {BaseView.meta_.abstract}")
        assert BaseView.meta_.abstract is True

        print("Projection options working correctly!")
