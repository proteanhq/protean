"""Register and activate accounts through endpoints that take Pydantic request models.

Build the app the way ``create_app`` in ``api_endpoint_complete_router/domain.py`` does,
with this file's ``domain`` and ``router``.

Usage, once the app is running:
    # POST /accounts/register with a valid payload
    curl -X POST http://localhost:8000/accounts/register \\
        -H "Content-Type: application/json" \\
        -d '{"account_id": "ACC-001", "email": "alice@example.com", "name": "Alice"}'

    # An invalid email fails the Pydantic model: 422
    curl -X POST http://localhost:8000/accounts/register \\
        -H "Content-Type: application/json" \\
        -d '{"account_id": "ACC-001", "email": "not-an-email", "name": "Alice"}'
"""

from fastapi import APIRouter
from pydantic import BaseModel, Field

from protean import Aggregate, Command, CommandHandler, Domain, current_domain, handle
from protean.exceptions import InvalidStateError
from protean.fields import Identifier, String

domain = Domain()


class Account(Aggregate):
    """An account a user signs in with."""

    account_id: Identifier(identifier=True)
    email: String(required=True)
    name: String(required=True, max_length=50)
    status: String(default="pending")

    def activate(self):
        if self.status != "pending":
            raise InvalidStateError(
                f"Cannot activate account in '{self.status}' status"
            )
        self.status = "active"


class RegisterAccount(Command, part_of="Account"):
    """A request to register a new account."""

    account_id: Identifier(required=True)
    email: String(required=True)
    name: String(required=True, max_length=50)


class ActivateAccount(Command, part_of="Account"):
    """A request to activate a pending account."""

    account_id: Identifier(required=True)


class AccountCommandHandler(CommandHandler, part_of=Account):
    """Handles the commands that change an Account."""

    @handle(RegisterAccount)
    def handle_register(self, command: RegisterAccount):
        account = Account(
            account_id=command.account_id,
            email=command.email,
            name=command.name,
        )
        current_domain.repository_for(Account).add(account)
        return account.account_id

    @handle(ActivateAccount)
    def handle_activate(self, command: ActivateAccount):
        account = current_domain.repository_for(Account).get(command.account_id)
        account.activate()
        current_domain.repository_for(Account).add(account)
        return account.account_id


class RegisterAccountRequest(BaseModel):
    """The body of an account registration request."""

    account_id: str = Field(..., min_length=1, description="Unique account identifier")
    email: str = Field(
        ..., pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", description="Valid email address"
    )
    name: str = Field(..., min_length=1, description="Account holder name")


class ActivateAccountRequest(BaseModel):
    """The body of an account activation request."""

    account_id: str = Field(..., min_length=1, description="Account to activate")


router = APIRouter(prefix="/accounts", tags=["accounts"])


@router.post("/register", status_code=201)
def register_account(body: RegisterAccountRequest):
    """Register a new account."""
    command = RegisterAccount(
        account_id=body.account_id,
        email=body.email,
        name=body.name,
    )
    result = current_domain.process(command, asynchronous=False)
    return {"account_id": result, "status": "registered"}


@router.post("/activate")
def activate_account(body: ActivateAccountRequest):
    """Activate an existing account."""
    command = ActivateAccount(account_id=body.account_id)
    result = current_domain.process(command, asynchronous=False)
    return {"account_id": result, "status": "activated"}


domain.init()
