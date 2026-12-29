# -*- coding: latin-1 -*-
# isort: skip_file
import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, Domain
from protean.fields import field

d = Domain()


class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)
    mood: str | None = field(max_length=50, default=None)


class CustomerModel(DatabaseModel, part_of=Customer, schema_name="crm_\u6f22"):
    pass


class CustomerSqliteModel(
    DatabaseModel,
    part_of=Customer,
    database_type="sqlite",
    schema_name="crm_\u6f22",
):
    name = sa.Column("\u6f22")
    mood = sa.Column("mood_\U0001f600")
