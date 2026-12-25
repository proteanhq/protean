from protean import Aggregate, Command, Domain
from protean.fields import Auto, DateTime, String
from protean.fields import field as make_field

domain = Domain(name="FunctionNames")


def build_auto(auto):
    class AutoArgument(Aggregate):
        key = Auto(identifier=True)

    return AutoArgument


def build_time(timestamp):
    class TimeArgument(Aggregate):
        seen_at = DateTime(auto_now_add=True)

    return TimeArgument


def build_alias(make_field):
    class AliasArgument(Command):
        key = Auto(identifier=True)

    return AliasArgument


def build_outer(auto):
    def build():
        class OuterArgument(Aggregate):
            key = Auto(identifier=True)

        return OuterArgument

    return build


def build_builtin(str):
    class BuiltinArgument(Aggregate):
        name = String(max_length=20)

    return BuiltinArgument


def build_module(uuid):
    class ModuleArgument(Aggregate):
        key = Auto(identifier=True)

    return ModuleArgument


class Direct(Command):
    note: str = make_field()
