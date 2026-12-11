from protean import Domain
from protean.fields import String

domain = Domain(name="Unindexed")


@domain.aggregate
class Customer:
    email = String()


@domain.repository(part_of=Customer)
class CustomerRepository:
    def by_email(self, email):
        return self._dao.query.filter(email=email).all()
