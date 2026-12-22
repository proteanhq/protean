# --8<-- [start:full]
import csv
import sys

from bookshelf import domain
from bookshelf.commands import AddBook

from protean.utils.processing import Priority, processing_priority


def import_catalog(csv_path: str) -> int:
    """Import the Vintage Press catalog with BULK priority."""
    count = 0
    with domain.domain_context(), processing_priority(Priority.BULK):
        with open(csv_path, newline="", encoding="utf-8") as f:
            for count, row in enumerate(csv.DictReader(f), 1):
                domain.process(
                    AddBook(
                        title=row["title"],
                        author=row["author"],
                        isbn=row["isbn"] or None,
                        price_amount=float(row["price"]),
                    )
                )
                if count % 10000 == 0:
                    print(f"Progress: {count:,} books imported...")

    print(f"Import complete: {count:,} books imported with BULK priority.")
    return count


if __name__ == "__main__":
    domain.init()
    import_catalog(sys.argv[1])
# --8<-- [end:full]
