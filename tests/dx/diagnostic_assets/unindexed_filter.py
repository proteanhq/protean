from protean import Aggregate, Domain, Repository
from protean.fields import field

domain = Domain(name="Unindexed")


class Customer(Aggregate):
    email: str | None = field(max_length=254, default=None)


class CustomerRepository(Repository, part_of=Customer):
    def by_email(self, email):
        return self._dao.query.filter(email=email).all()
