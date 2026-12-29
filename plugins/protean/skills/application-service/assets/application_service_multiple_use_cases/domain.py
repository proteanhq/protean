"""Create and change accounts through one application service with several use cases.

Usage:
    with domain.domain_context():
        svc = AccountApplicationServices()
        account_id = svc.create_account(email="user@example.com", name="User")
        svc.activate_account(account_id=account_id)
        svc.change_email(account_id=account_id, new_email="new@example.com")
        svc.deactivate_account(account_id=account_id)
"""

from protean import Aggregate, ApplicationService, Domain, current_domain, use_case
from protean.fields import field

domain = Domain()


class Account(Aggregate):
    """An account a user signs in with."""

    email: str = field(max_length=254)
    name: str = field(max_length=100)
    status: str = field(
        max_length=20, choices=["PENDING", "ACTIVE", "SUSPENDED"], default="PENDING"
    )

    def activate(self):
        self.status = "ACTIVE"

    def deactivate(self):
        self.status = "SUSPENDED"

    def change_email(self, new_email: str):
        self.email = new_email


class AccountApplicationServices(ApplicationService, part_of=Account):
    """Use cases that create and change accounts."""

    @use_case
    def create_account(self, email: str, name: str) -> str:
        account = Account(email=email, name=name)
        current_domain.repository_for(Account).add(account)
        return account.id

    @use_case
    def activate_account(self, account_id: str) -> None:
        account = current_domain.repository_for(Account).get(account_id)
        account.activate()
        current_domain.repository_for(Account).add(account)

    @use_case
    def deactivate_account(self, account_id: str) -> None:
        account = current_domain.repository_for(Account).get(account_id)
        account.deactivate()
        current_domain.repository_for(Account).add(account)

    @use_case
    def change_email(self, account_id: str, new_email: str) -> None:
        account = current_domain.repository_for(Account).get(account_id)
        account.change_email(new_email)
        current_domain.repository_for(Account).add(account)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        svc = AccountApplicationServices()

        account_id = svc.create_account(email="alice@example.com", name="Alice")
        print(f"Created account: {account_id}")

        svc.activate_account(account_id=account_id)
        account = current_domain.repository_for(Account).get(account_id)
        print(f"Account status: {account.status}")

        svc.change_email(account_id=account_id, new_email="alice.new@example.com")
        account = current_domain.repository_for(Account).get(account_id)
        print(f"Account email: {account.email}")

        svc.deactivate_account(account_id=account_id)
        account = current_domain.repository_for(Account).get(account_id)
        print(f"Account status: {account.status}")
