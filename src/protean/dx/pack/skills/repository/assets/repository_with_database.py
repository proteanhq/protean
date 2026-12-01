"""Give Report a repository that serves every database type.

When the provider is PostgreSQL, Protean uses a repository registered with
`database_type="postgresql"` in place of this one.

Usage:
    repo = domain.repository_for(Report)
"""

from protean import Domain, Index
from protean.fields import Decimal, Identifier, String

domain = Domain()


@domain.aggregate(indexes=[Index("report_type"), Index("generated_by")])
class Report:
    """An analytics report on business results."""

    report_id: Identifier(identifier=True)
    title: String(required=True, max_length=200)
    report_type: String(required=True, max_length=50)
    generated_by: String(required=True, max_length=100)
    total_value: Decimal(precision=19, scale=4, default=0)


@domain.repository(part_of=Report)
class ReportRepository:
    """Report queries that run on any database."""

    def find_by_type(self, report_type: str):
        return self.query.filter(report_type=report_type).all()

    def find_by_author(self, author: str):
        return self.query.filter(generated_by=author).all()


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        repo = domain.repository_for(Report)

        repo.add(
            Report(
                report_id="RPT-001",
                title="Q4 Sales Report",
                report_type="sales",
                generated_by="analyst-1",
                total_value=1250000.00,
            )
        )
        repo.add(
            Report(
                report_id="RPT-002",
                title="Monthly Expense Report",
                report_type="expenses",
                generated_by="analyst-2",
                total_value=85000.00,
            )
        )

        sales_reports = repo.find_by_type("sales")
        print(f"Sales reports: {len(sales_reports)}")

        analyst_reports = repo.find_by_author("analyst-1")
        print(f"Reports by analyst-1: {len(analyst_reports)}")
