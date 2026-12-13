from protean.core.command import BaseCommand


def is_command(message):
    return isinstance(message, BaseCommand)


def dispatch(
    message: BaseCommand,
) -> None:
    return None
