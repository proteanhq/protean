# isort: skip_file
import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, Domain, Entity

d = Domain(
    config={
        "databases": {
            "default": {"provider": "memory"},
            "crm": {"provider": "sqlite", "database_uri": "sqlite:///crm.db"},
        }
    }
)


class Customer(Aggregate, database="crm"):
    name: str | None = None


class Contact(Entity, part_of=Customer):
    phone: str | None = None


class ContactSqliteModel(DatabaseModel, part_of=Contact, database_type="sqlite"):
    phone = sa.Column("phone_number")
