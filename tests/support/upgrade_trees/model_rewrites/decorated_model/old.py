# isort: skip_file
import sqlalchemy as sql
from protean import Domain
from protean.fields import String

d = Domain()


@d.aggregate(schema_name="crm_customers")
class Customer:
    name = String(referenced_as="full_name")
    nickname = String()


@d.database_model(part_of=Customer, database_type="sqlite")
class CustomerCustomModel:
    nickname = sql.Column(sql.Text)
