from protean._deprecation import external_stacklevel, warn_from_registry


def warn_site():
    warn_from_registry("dao_update", "x", stacklevel=external_stacklevel())
