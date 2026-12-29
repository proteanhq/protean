"""Functions that initialize the domain a module passes to them."""

from typing import overload


def start(domain):
    domain.init(traverse=False)


def start_named(name, *, domain):
    domain.name = name
    start(domain)


def start_first(first, second):
    first.init(traverse=False)


def start_second(first, second):
    second.init(traverse=False)


def start_after(domain, steps):
    if steps:
        start_after(domain, steps - 1)
    else:
        domain.init(traverse=False)


@overload
def start_typed(domain: str) -> None: ...
@overload
def start_typed(domain: object) -> None: ...
def start_typed(domain):
    domain.init(traverse=False)


def start_with_folder(domain):
    domain.init()


def start_another(domain, make):
    domain = make()
    domain.init(traverse=False)
