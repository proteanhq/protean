# --8<-- [start:addresses]
from identity import domain
from identity.customer.customer import Customer

from protean import Command, CommandHandler, handle
from protean.fields import Identifier, String
from protean.utils.globals import current_domain


class AddAddress(Command, part_of=Customer):
    customer_id = Identifier(required=True)
    street = String(required=True)
    city = String(required=True)


domain.register(AddAddress)


class RemoveAddress(Command, part_of=Customer):
    customer_id = Identifier(required=True)
    address_id = Identifier(required=True)


domain.register(RemoveAddress)


class SetDefaultAddress(Command, part_of=Customer):
    customer_id = Identifier(required=True)
    address_id = Identifier(required=True)


domain.register(SetDefaultAddress)


class ManageAddressesHandler(CommandHandler, part_of=Customer):
    @handle(AddAddress)
    def add_address(self, command):
        repo = current_domain.repository_for(Customer)
        customer = repo.get(command.customer_id)
        customer.add_address(command.street, command.city)
        repo.add(customer)

    @handle(RemoveAddress)
    def remove_address(self, command):
        repo = current_domain.repository_for(Customer)
        customer = repo.get(command.customer_id)
        customer.remove_address(command.address_id)
        repo.add(customer)

    @handle(SetDefaultAddress)
    def set_default_address(self, command):
        repo = current_domain.repository_for(Customer)
        customer = repo.get(command.customer_id)
        customer.set_default_address(command.address_id)
        repo.add(customer)


domain.register(ManageAddressesHandler)


# --8<-- [end:addresses]
