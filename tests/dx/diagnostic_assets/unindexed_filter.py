from protean import Aggregate, Domain, Repository
from protean.fields import String

domain = Domain(name="Unindexed")


class Customer(Aggregate):
    email = String()


class CustomerRepository(Repository, part_of=Customer):
    def by_email(self, email):
        return self._dao.query.filter(email=email).all()
