# isort: skip_file
import sqlalchemy as sa
from protean import DatabaseModel, Domain, Index
from protean.fields import String

d = Domain()
KIND = "sqlite"
NAME = "columns"
OPTIONS = {"schema_name": "unpacked"}
INDEXES = [Index("email")]
RAW = Index.from_sql("sqlite", "CREATE INDEX raw ON raw (email)")


@d.aggregate
class Columns:
    columns = String(referenced_as="columns_name")
    nickname = String()


class ColumnsModel(DatabaseModel, part_of=Columns):
    nickname = sa.Column(sa.Text)


@d.aggregate
class Table:
    table = String(referenced_as="table_name")


class TableModel(DatabaseModel, part_of=Table, schema_name=NAME):
    pass


@d.aggregate
class Indexed:
    indexed = String(max_length=50, referenced_as="indexed_name")


class IndexedModel(DatabaseModel, part_of=Indexed, indexes=INDEXES):
    pass


@d.aggregate
class Dialect:
    dialect = String(max_length=50, referenced_as="dialect_name")


class DialectModel(
    DatabaseModel,
    part_of=Dialect,
    indexes=[Index.from_sql(KIND, "CREATE INDEX a ON dialect (dialect)")],
):
    pass


@d.aggregate
class Unpacked:
    unpacked = String(referenced_as="unpacked_name")


class UnpackedModel(DatabaseModel, part_of=Unpacked, **OPTIONS):
    pass


@d.aggregate
class Declared:
    declared = String(referenced_as="declared_name")


class DeclaredSqliteModel(DatabaseModel, part_of=Declared, database_type="sqlite"):
    declared = sa.Column("other", sa.Text)


@d.aggregate
class Typed:
    typed = String(referenced_as="typed_name")


class TypedModel(DatabaseModel, part_of=Typed, database_type=KIND):
    pass


@d.aggregate
class Double:
    double = String(referenced_as="double_name")


class OrphanModel(DatabaseModel):
    pass


class FirstModel(DatabaseModel, part_of=Double, database_type="sqlite"):
    pass


class SecondModel(DatabaseModel, part_of=Double, database_type="sqlite"):
    pass


@d.aggregate
class Lost:
    lost = String(referenced_as="lost_name")


class LostModel(DatabaseModel, part_of="elsewhere.Lost"):
    pass


@d.aggregate
class Options:
    options = String(referenced_as="options_name")


class OptionsSqliteModel(
    DatabaseModel, part_of=Options, database_type="sqlite", **OPTIONS
):
    pass


@d.aggregate
class Vendor:
    vendor = String(referenced_as="vendor_name")


class VendorModel(DatabaseModel, part_of=Vendor, database_type="warehouse"):
    pass


@d.aggregate
class Taken:
    taken = String(referenced_as="taken_name")


def TakenSqliteModel():
    return None


@d.aggregate
class Hidden:
    sa = String(referenced_as="hidden_name")


@d.aggregate
class Entry:
    entry = String(referenced_as="entry_name")


class EntryModel(DatabaseModel, part_of=Entry, indexes=[RAW]):
    pass


@d.aggregate
class Spread:
    spread = String(max_length=50, referenced_as="spread_name")


class SpreadModel(DatabaseModel, part_of=Spread, indexes=[*INDEXES]):
    pass
