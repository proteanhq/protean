"""Constants and call predicates shared by the IR modules."""

from __future__ import annotations

import json
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

#: The IR type of an identity value, by the domain's ``identity_type``.
IDENTITY_IR_TYPES: Mapping[str, str] = MappingProxyType(
    {"string": "String", "integer": "Integer", "uuid": "UUID"}
)

#: The keys that hold a numeric bound on a field's value.
VALUE_BOUND_KEYS = ("min_value", "max_value", "greater_than", "less_than")

#: Every key that holds a length, value, precision or scale bound in a field's IR
#: entry. The builder writes these keys, and the ``VALUE_OBJECT_ENTITY_MISMATCH``
#: diagnostic compares them. ``pattern`` is no bound and stays out.
BOUND_KEYS = ("max_length", "min_length", *VALUE_BOUND_KEYS, "precision", "scale")

#: Libraries whose use marks a call as reaching outside the process. The
#: ``IO_INSIDE_UNIT_OF_WORK`` upgrade check and the
#: ``HANDLER_PERSISTS_AND_CALLS_OUT`` diagnostic both read this set. A client added
#: here applies to both.
#:
#: The match goes by import on purpose. A match on bare verb names would flag
#: ``repository_for(Order).get(id)``, the most common call inside a Unit of Work.
#: Users learn to ignore a check that fires on correct code.
EXTERNAL_IO_MODULES = frozenset(
    {"httpx", "requests", "urllib", "urllib3", "aiohttp", "smtplib"}
)

#: Verbs that reach the network, matched only against a callee rooted in
#: :data:`EXTERNAL_IO_MODULES`. Without this set, the module alone would flag
#: `urllib.parse.urlencode` (pure string work) and `requests.Session` (a
#: constructor).
EXTERNAL_IO_VERBS = frozenset(
    {"get", "post", "put", "patch", "delete", "head", "options", "request", "send"}
)

#: Names that count wherever the callee chain resolves to them, whatever its
#: root. `publish` is the broker API, and the other names are unambiguous. A name
#: counts only when the whole callee resolves to a dotted path. A receiver held
#: on a local or reached through a subscript (`brokers["default"].publish`) does
#: not resolve. This set catches the module-rooted spellings
#: (`urllib.request.urlopen`) and misses the receiver-held ones.
UNAMBIGUOUS_IO_NAMES = frozenset(
    {"publish", "send_email", "sendmail", "send_message", "urlopen"}
)


def is_external_io_call(callee_fqn: str | None) -> bool:
    """Return whether *callee_fqn* names a call that reaches outside the process.

    An unresolved callee returns ``False``. A name in
    :data:`UNAMBIGUOUS_IO_NAMES` counts whatever its root (`some.pkg.publish`).
    Any other callee counts only when it is rooted in a known I/O library and
    named like a request (`httpx.post`).
    """
    if not callee_fqn:
        return False
    name = callee_fqn.rpartition(".")[2]
    if name in UNAMBIGUOUS_IO_NAMES:
        return True
    return callee_fqn.partition(".")[0] in EXTERNAL_IO_MODULES and name in (
        EXTERNAL_IO_VERBS
    )


#: The framework accessor that returns a repository. The match is on the
#: trailing name. `current_domain` can be imported from `protean` or from
#: `protean.utils.globals`, and the two paths resolve to different fully qualified
#: names. The name is distinctive enough that a trailing match cannot collide.
PERSISTENCE_ACCESSORS = frozenset({"repository_for"})


def is_persistence_call(callee_fqn: str | None) -> bool:
    """Return whether *callee_fqn* names a call that returns a repository."""
    if not callee_fqn:
        return False
    return callee_fqn.rpartition(".")[2] in PERSISTENCE_ACCESSORS


#: Top-level IR keys that are volatile or derived, and so left out of content
#: comparison. The content checksum
#: (:meth:`protean.ir.builder.IRBuilder._compute_checksum`) and
#: :func:`protean.ir.diff.diff_ir` both read this set. With different keys,
#: ``protean ir check`` (staleness) and ``protean ir diff`` could return
#: different answers on whether a domain changed.
#:
#: - ``$schema`` and ``ir_version`` mark the format and the framework version.
#: - ``generated_at`` is the materialization timestamp.
#: - ``checksum`` is the content digest.
#: - ``elements`` is an index derived from the content sections.
VOLATILE_IR_KEYS = frozenset(
    {"$schema", "ir_version", "generated_at", "checksum", "elements"}
)

#: Top-level IR keys stripped from the canonical baseline output
#: (``protean ir show --canonical`` and the ``--fix`` staleness hook). The set
#: is a strict subset of :data:`VOLATILE_IR_KEYS`, which governs content
#: comparison. This set governs what a persisted snapshot drops.
#:
#: Of these keys, only ``generated_at`` is non-deterministic. A
#: baseline keeps ``$schema`` and ``ir_version`` as readable version markers,
#: and keeps ``checksum`` and ``elements`` because they derive from the content.
#: ``ir diff`` and ``ir check`` ignore all four. A committed
#: ``.protean/ir.json`` then changes only when the domain contract does, and
#: never for a timestamp alone.
CANONICAL_EXCLUDED_KEYS = frozenset({"generated_at"})


def canonical_ir(ir: dict[str, Any]) -> dict[str, Any]:
    """Return a shallow copy of *ir* with :data:`CANONICAL_EXCLUDED_KEYS` removed.

    Use it for a baseline committed to version control. ``ir diff`` and ``ir
    check`` compare the result the same as the full IR, because both ignore the
    stripped keys.
    """
    return {k: v for k, v in ir.items() if k not in CANONICAL_EXCLUDED_KEYS}


def canonical_ir_json(ir: dict[str, Any]) -> str:
    """Serialize *ir* to the canonical baseline JSON string, with no trailing newline.

    The output is :func:`canonical_ir` as key-sorted JSON with a 2-space indent.
    Every writer of a committed ``.protean/ir.json`` baseline must go through
    this function, so all baselines render one way. ``protean ir show
    --canonical``, the ``--fix`` staleness hook and ``protean schema generate``
    (``write_ir``) call this function. Their output is byte-identical. A different
    timestamp or key order would otherwise show as a diff in the baseline.
    """
    return json.dumps(canonical_ir(ir), indent=2, sort_keys=True)
