"""Functions that initialize the domain a module passes to them."""


def start(domain):
    domain.init(traverse=False)


def start_named(name, *, domain):
    domain.name = name
    start(domain)


def start_with_folder(domain):
    domain.init()


def start_another(domain, make):
    domain = make()
    domain.init(traverse=False)
