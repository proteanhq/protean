import protean
from protean import Command, Domain
from protean.fields import Auto

domain = Domain(name="FunctionBases")


def build_base(Command):
    class BaseArgument(Command):
        key = Auto(identifier=True)

    return BaseArgument


def build_dotted(protean):
    class DottedBaseArgument(protean.Command):
        key = Auto(identifier=True)

    return DottedBaseArgument


def build_vendor():
    from vendor import VendorBase as Command

    class VendorImport(Command):
        key = Auto(identifier=True)

    return VendorImport


def build_local_import():
    from protean.core.command import BaseCommand

    class LocalImport(BaseCommand):
        key = Auto(identifier=True)

    return LocalImport


def build_local_alias():
    from protean import Command as Message

    class LocalAlias(Message):
        key = Auto(identifier=True)

    return LocalAlias


def build_local_module():
    import protean.core.command as commands

    class LocalModule(commands.BaseCommand):
        key = Auto(identifier=True)

    return LocalModule


def build_unshadowed():
    class Unshadowed(Command):
        key = Auto(identifier=True)

    return Unshadowed


class Direct(protean.Command):
    key = Auto(identifier=True)
