"""Objects a test hands to the modules of a copied tree before it imports them."""

from typing import Any

domains: dict[str, Any] = {}
classes: dict[str, Any] = {}
imports: dict[str, int] = {}
