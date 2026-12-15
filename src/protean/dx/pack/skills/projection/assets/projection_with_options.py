"""Set options on projections through the decorator.

Usage:
    user = UserDirectory(
        user_id="USR-001", first_name="Alice",
        last_name="Smith", email="alice@example.com",
    )
    domain.repository_for(UserDirectory).add(user)
"""

from protean import Domain
from protean.core.database_model import BaseDatabaseModel
from protean.fields import Identifier, Integer, String

domain = Domain()


@domain.projection(order_by=("last_name",), limit=50)
class UserDirectory:
    """A read model for looking up users."""

    user_id: Identifier(identifier=True, required=True)
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50)
    email: String(required=True)


@domain.database_model(part_of=UserDirectory, schema_name="user_directory_view")
class UserDirectoryModel(BaseDatabaseModel):
    """Sets the table name for UserDirectory."""


@domain.projection(limit=None)
class FullReport:
    """A generated report."""

    report_id: Identifier(identifier=True, required=True)
    title: String(max_length=200, required=True)
    row_count: Integer(default=0)


@domain.projection(abstract=True)
class BaseView:
    """The common base of the concrete views."""

    age: Integer(default=0)


class ConcreteView(BaseView):
    """A concrete view built on BaseView."""

    view_id: Identifier(identifier=True)
    name: String(max_length=100)


domain.register(ConcreteView)


if __name__ == "__main__":
    domain.init(traverse=False)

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
