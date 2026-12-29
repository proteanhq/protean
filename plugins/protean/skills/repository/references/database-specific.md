# Database-Specific Repositories

## Overview

By default, a repository works with all databases (`database_type="ALL"`). A repository bound to one database type, such as `database_type="postgresql"`, is selected when the active provider is that type. Use one for database-specific features such as JSON operators or full-text search.

## Code

The complete implementation is in [assets/repository_with_database/domain.py](../assets/repository_with_database/domain.py).

## How Database Selection Works

The examples on this page use this aggregate. The repositories filter on `report_type` and `total_value`, so it declares an index led by each:

```python
from decimal import Decimal


class Report(Aggregate, indexes=[Index("report_type"), Index("total_value")]):
    report_id: str = auto(identifier=True)
    title: str = field(max_length=200)
    report_type: str = field(max_length=50)
    total_value: Decimal = field(precision=19, scale=4, default=Decimal(0))
```

### Resolution Priority

When `domain.repository_for(Report)` is called:
1. Protean checks the active provider's database type (e.g., `"postgresql"`)
2. If a repository with `database_type="postgresql"` exists, it's used
3. Otherwise, the `database_type="ALL"` repository is used
4. If no custom repository exists at all, a default is generated

### Multiple Repositories Per Aggregate

One aggregate can have a generic and a database-specific repository:

```python
class ReportRepository(Repository, part_of=Report):  # database_type="ALL" (default)
    """Generic repository: used for SQLite, in-memory, etc."""
    def find_by_type(self, report_type):
        return self.query.filter(report_type=report_type).all()

class PostgresReportRepository(Repository, part_of=Report, database_type="postgresql"):
    """PostgreSQL-specific: used when connected to PostgreSQL."""
    def find_by_type(self, report_type):
        return self.query.filter(report_type=report_type).all()

    def find_high_value_reports(self, min_value):
        """PostgreSQL-optimized query."""
        return self.query.filter(total_value__gte=min_value).all()
```

## Configuration

Database providers are configured in the domain's TOML configuration:

```toml
[databases.default]
provider = "postgresql"
database_uri = "postgresql://user:pass@localhost:5432/mydb"

[databases.analytics]
provider = "sqlite"
database_uri = "sqlite:///analytics.db"
```

The aggregate's `database` option determines which database it connects to:

```python
class AnalyticsReport(Aggregate, database="analytics"):
    """Uses the 'analytics' SQLite database."""
    report_id: str = auto(identifier=True)
    # ...
```

## Related
- [Default Repository](./default-repository.md): Auto-generated generic repository
- [Custom Queries](./custom-queries.md): Writing query methods
- [Anti-patterns](./anti-patterns.md): Common mistakes
