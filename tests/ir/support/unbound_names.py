"""A shared type that quotes a name this module does not bind."""

type QuotedAddress = "Address"  # noqa: F821 - the class that uses the type binds the name
