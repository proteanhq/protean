"""Create and change accounts through one application service with several use cases.

Usage:
    domain.init(traverse=False)
    with domain.domain_context():
        svc = AccountApplicationServices()
        account_id = svc.create_account(email="user@example.com", name="User")
        svc.activate_account(account_id=account_id)
        svc.change_email(account_id=account_id, new_email="new@example.com")
        svc.deactivate_account(account_id=account_id)
"""

from protean import Domain, current_domain, use_case
from protean.fields import Identifier, String

domain = Domain()


@domain.aggregate
class Account:
    """A user account that can be activated and suspended."""

    email: String(required=True)
    name: String(required=True)
    status: String(choices=["PENDING", "ACTIVE", "SUSPENDED"], default="PENDING")

    def activate(self):
        self.status = "ACTIVE"

    def deactivate(self):
        self.status = "SUSPENDED"

    def change_email(self, new_email: str):
        self.email = new_email


@domain.application_service(part_of=Account)
class AccountApplicationServices:
    """Use cases that create and change accounts."""

    @use_case
    def create_account(self, email: str, name: str) -> Identifier:
        account = Account(email=email, name=name)
        current_domain.repository_for(Account).add(account)
        return account.id

    @use_case
    def activate_account(self, account_id: Identifier) -> None:
        account = current_domain.repository_for(Account).get(account_id)
        account.activate()
        current_domain.repository_for(Account).add(account)

    @use_case
    def deactivate_account(self, account_id: Identifier) -> None:
        account = current_domain.repository_for(Account).get(account_id)
        account.deactivate()
        current_domain.repository_for(Account).add(account)

    @use_case
    def change_email(self, account_id: Identifier, new_email: str) -> None:
        account = current_domain.repository_for(Account).get(account_id)
        account.change_email(new_email)
        current_domain.repository_for(Account).add(account)


if __name__ == "__main__":
    domain.init(traverse=False)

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
