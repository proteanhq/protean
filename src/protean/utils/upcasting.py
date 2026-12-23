"""Upcaster chains that bring stored event payloads up to the current schema version.

The chains are internal to Protean, and user code does not call them.
"""

from __future__ import annotations

import logging
from typing import Any

from protean.exceptions import ConfigurationError

logger = logging.getLogger(__name__)


class UpcasterChain:
    """Build, check and apply the upcaster chains of every event type.

    During domain initialisation, ``register_upcaster`` records each upcaster as
    a directed edge from ``from_version`` to ``to_version``, grouped by event base
    type. The base type is the type string without the version, such as
    ``"MyDomain.OrderPlaced"``. ``build_chains()`` computes the full chain from
    every version that has an upcaster to the terminal (current) version and
    stores it for O(1) lookup at read time. ``Message.to_domain_object``
    consults the chains for a stored type string with no direct match in
    ``_events_and_commands``.
    """

    def __init__(self) -> None:
        # Holds the edges registered before ``build_chains()`` runs, keyed by
        # event base type. Each edge is (from_version, to_version, upcaster
        # class).
        self._edges: dict[str, list[tuple[int, int, type]]] = {}

        # ``build_chains()`` fills this. Each (event base type, from_version) pair
        # maps to the ordered upcaster instances that reach the current version.
        self._chains: dict[tuple[str, int], list[Any]] = {}

        # Maps each old type string to the current event class.
        self._version_map: dict[str, type] = {}

    def register_upcaster(
        self,
        event_base_type: str,
        from_version: int,
        to_version: int,
        upcaster_cls: type,
    ) -> None:
        """Record one upcaster edge.

        Domain init calls this before ``build_chains()``.
        """
        self._edges.setdefault(event_base_type, []).append(
            (from_version, to_version, upcaster_cls)
        )

    def build_chains(self, events_and_commands: dict[str, type]) -> None:
        """Build and check every upcaster chain from the registered edges.

        ``domain.init()`` calls this once. It also maps each old type string to
        the current event class, for ``resolve_event_class()``. When
        every chain reaches the current version, an older version with no
        upcaster is accepted, because no payload may exist at that version.
        ``protean check`` reports the gap as ``UPCASTER_GAP``.

        Raises:
            ConfigurationError: Two upcasters share an ``(event_type,
                from_version)`` pair, the version graph has a cycle, the chains
                do not converge on one terminal version, or a chain does not
                reach the current ``__version__``.
        """
        if not self._edges:
            return

        for event_base_type, edges in self._edges.items():
            self._build_chain_for_event(event_base_type, edges, events_and_commands)

        # Edges are no longer needed after building.
        self._edges.clear()

    def _build_chain_for_event(
        self,
        event_base_type: str,
        edges: list[tuple[int, int, type]],
        events_and_commands: dict[str, type],
    ) -> None:
        adjacency: dict[int, tuple[int, type]] = {}
        all_from: set[int] = set()
        all_to: set[int] = set()

        for from_v, to_v, cls in edges:
            if from_v in adjacency:
                existing = adjacency[from_v]
                raise ConfigurationError(
                    f"Duplicate upcaster for `{event_base_type}` "
                    f"from version `{from_v}`: "
                    f"`{existing[1].__name__}` (→ {existing[0]}) and "
                    f"`{cls.__name__}` (→ {to_v})"
                )
            adjacency[from_v] = (to_v, cls)
            all_from.add(from_v)
            all_to.add(to_v)

        terminal_versions = all_to - all_from
        if len(terminal_versions) != 1:
            raise ConfigurationError(
                f"Upcaster chain for `{event_base_type}` does not converge "
                f"to a single current version. "
                f"Terminal versions found: {sorted(terminal_versions)}"
            )
        current_version = terminal_versions.pop()

        current_type_string = f"{event_base_type}.v{current_version}"
        current_cls = events_and_commands.get(current_type_string)
        if current_cls is None:
            raise ConfigurationError(
                f"Upcaster chain for `{event_base_type}` targets version "
                f"`{current_version}`, but no event is registered with type "
                f"string `{current_type_string}`"
            )

        for start_version in all_from:
            chain: list[Any] = []
            visited: set[int] = set()
            v = start_version

            while v in adjacency:
                if v in visited:
                    raise ConfigurationError(
                        f"Cycle detected in upcaster chain for "
                        f"`{event_base_type}` at version `{v}`"
                    )
                visited.add(v)
                to_v, upcaster_cls = adjacency[v]
                # The chain creates each upcaster once and reuses it on every read.
                chain.append(upcaster_cls())
                v = to_v

            if v != current_version:
                raise ConfigurationError(
                    f"Upcaster chain for `{event_base_type}` starting at "
                    f"`{start_version}` does not reach current version "
                    f"`{current_version}` (ends at `{v}`)"
                )

            self._chains[(event_base_type, start_version)] = chain
            self._version_map[f"{event_base_type}.v{start_version}"] = current_cls

    def upcast(
        self, event_base_type: str, from_version: int, data: dict[str, Any]
    ) -> dict[str, Any]:
        """Return ``data`` passed through the chain for this base type and version.

        Returns ``data`` unchanged when no chain exists for the pair.
        """
        chain = self._chains.get((event_base_type, from_version))
        if not chain:
            return data

        for upcaster in chain:
            data = upcaster.upcast(data)

        return data

    def resolve_event_class(self, type_string: str) -> type | None:
        """Map an old type string to the current event class, or ``None``."""
        return self._version_map.get(type_string)

    def needs_upcasting(self, type_string: str) -> bool:
        """Return whether an upcaster chain exists for ``type_string``."""
        return type_string in self._version_map


def upcaster_event_name(event_type: type | str) -> str:
    """Return the bare event name of an upcaster's ``event_type``.

    Protean builds the ``Domain.Name`` base type string from this name.
    ``event_type`` is the Event class or a string forward reference, and both
    forms give the same name.
    """
    return event_type if isinstance(event_type, str) else event_type.__name__


def missing_upcaster_source_versions(
    edges: list[tuple[int, int]], current_version: int
) -> list[int]:
    """Return the prior versions that have no upcaster path to the current version.

    ``edges`` are an event's registered upcaster ``(from_version, to_version)``
    pairs, and N is its current ``__version__``. The function returns, in
    ascending order, each version in ``1..N-1`` whose stored payloads cannot be
    upcast to N. Without this build-time check, such a gap shows only when a
    read raises ``DeserializationError``. A version is a gap when following the
    edges from it never reaches N. A version with no edges at all is a gap. The
    function stops on a cycle. ``build_chains`` rejects a cyclic chain earlier.
    """
    # A valid chain has one edge per source version. ``build_chains`` rejects
    # duplicate sources before this runs.
    adjacency: dict[int, int] = dict(edges)

    missing: list[int] = []
    for version in range(1, current_version):
        current = version
        seen: set[int] = set()
        while current in adjacency and current not in seen:
            seen.add(current)
            current = adjacency[current]
        if current != current_version:
            missing.append(version)
    return missing
