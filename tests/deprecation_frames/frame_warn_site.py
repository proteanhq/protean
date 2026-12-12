from protean._deprecation import external_stacklevel, warn_from_registry


def warn_site():
    warn_from_registry("is_event_sourced_alias", "x", stacklevel=external_stacklevel())
