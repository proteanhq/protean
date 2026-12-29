# isort: skip_file
from protean import Domain
from protean.fields import String

d = Domain(
    config={
        "databases": {
            "default": {"provider": "memory"},
            "crm": {"provider": "sqlite", "database_uri": "sqlite:///crm.db"},
        }
    }
)


@d.aggregate(database="crm")
class Customer:
    name = String()


@d.entity(part_of=Customer)
class Contact:
    phone = String(referenced_as="phone_number")
