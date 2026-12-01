"""Staleness checks that compare a materialized IR with the live domain."""

from __future__ import annotations

import json
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any

from protean.exceptions import NoDomainException
from protean.ir import SCHEMA_VERSION
from protean.ir.builder import IRBuilder
from protean.ir.config import load_config
from protean.ir.diagnostics import Diagnostic, DiagnosticCode, build_diagnostic
from protean.utils.domain_discovery import derive_domain

if TYPE_CHECKING:
    from protean.ir.config import CompatConfig

__all__ = [
    "StalenessResult",
    "StalenessStatus",
    "check_staleness",
    "load_stored_ir",
    "staleness_diagnostic",
]

_IR_FILENAME = "ir.json"


class StalenessStatus(StrEnum):
    """Outcome of a staleness check."""

    FRESH = "fresh"
    """The materialized IR matches the live domain."""

    STALE = "stale"
    """The domain has changed since the IR was materialized."""

    NO_IR = "no_ir"
    """No materialized IR file was found in the given directory."""

    VERSION_MISMATCH = "version_mismatch"
    """The materialized IR was built against a different IR schema version.

    A checksum from another schema version cannot be compared with the live
    checksum. Regenerate the baseline against the current
    :data:`~protean.ir.SCHEMA_VERSION`.
    """


@dataclass(frozen=True)
class StalenessResult:
    """Result returned by :func:`check_staleness`."""

    status: StalenessStatus

    domain_checksum: str | None
    """Checksum computed from the live domain, or ``None`` if unavailable."""

    stored_checksum: str | None
    """Checksum read from the materialized IR file, or ``None`` if no IR."""

    ir_file: Path | None
    """Absolute path to the IR file that was checked, or ``None`` if absent."""

    stored_version: str | None = None
    """``ir_version`` of the materialized IR, set only on a ``VERSION_MISMATCH`` outcome.

    Every other outcome leaves it ``None``, even when the stored file carries
    an ``ir_version``.
    """

    current_version: str | None = None
    """Current schema version the live domain builds against, or ``None`` if
    the version was not compared (e.g. FRESH/STALE/NO_IR outcomes)."""


def load_stored_ir(protean_dir: Path | str) -> tuple[dict[str, Any], Path] | None:
    """Return ``(ir, path)`` for ``<protean_dir>/ir.json``, or ``None`` when the file does not exist.

    Raises:
        ValueError: When the file exists but cannot be read as UTF-8, is not
            valid JSON, or is not a JSON object.
    """
    ir_path = Path(protean_dir) / _IR_FILENAME
    if not ir_path.exists():
        return None
    try:
        content = ir_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"Could not read {ir_path}: {exc}") from exc
    try:
        data = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {ir_path}: {exc}") from exc
    if isinstance(data, dict):
        return data, ir_path
    # Callers treat ``ValueError`` as "ir.json is unusable", so this case
    # raises it in place of ``TypeError``.
    raise ValueError(f"{ir_path} is not a JSON object")


def check_staleness(
    domain_module: str,
    protean_dir: Path | str = ".protean",
    *,
    config: CompatConfig | None = None,
) -> StalenessResult:
    """Check the materialized IR against the checksum of the live domain's IR.

    Imports and initialises the domain to build its live IR, unless the
    stored IR is missing, has a different schema version, or staleness
    checking is turned off.

    Args:
        domain_module: Dotted module path or file path of the domain, such as
            ``"my_app.domain"`` or ``"my_app/domain.py"``.
        protean_dir: Directory that holds the materialized ``ir.json``.
        config: Compatibility config. When ``None``, it is loaded from
            ``<protean_dir>/config.toml``.

    Returns:
        A :class:`StalenessResult` whose status is one of:

        - ``FRESH``: the checksums match, or staleness checking is off.
        - ``STALE``: the checksums differ.
        - ``NO_IR``: there is no ``ir.json`` in ``protean_dir``.
        - ``VERSION_MISMATCH``: the stored ``ir_version`` differs from the
          current :data:`~protean.ir.SCHEMA_VERSION`, so the stored IR must be
          regenerated.

    Raises:
        ValueError: If ``ir.json`` cannot be read or is not valid JSON.
        NoDomainException: If no domain can be derived from ``domain_module``.
    """
    if config is None:
        config = load_config(protean_dir)

    if not config.staleness_enabled:
        return StalenessResult(
            status=StalenessStatus.FRESH,
            domain_checksum=None,
            stored_checksum=None,
            ir_file=None,
        )

    stored = load_stored_ir(protean_dir)
    if stored is None:
        return StalenessResult(
            status=StalenessStatus.NO_IR,
            domain_checksum=None,
            stored_checksum=None,
            ir_file=None,
        )

    stored_ir, ir_path = stored
    stored_checksum: str | None = stored_ir.get("checksum")

    # A checksum built under an older or newer schema version cannot be
    # compared with the live checksum. Building the live IR would only report a
    # misleading STALE. This check skips a baseline with no ``ir_version``. A
    # non-string ``ir_version`` from a corrupt baseline becomes a ``str``. The
    # result field then keeps its ``str | None`` type for JSON consumers.
    raw_version = stored_ir.get("ir_version")
    stored_version: str | None = str(raw_version) if raw_version is not None else None
    if stored_version is not None and stored_version != SCHEMA_VERSION:
        return StalenessResult(
            status=StalenessStatus.VERSION_MISMATCH,
            domain_checksum=None,
            stored_checksum=stored_checksum,
            ir_file=ir_path.resolve(),
            stored_version=stored_version,
            current_version=SCHEMA_VERSION,
        )

    domain = derive_domain(domain_module)
    if domain is None:
        raise NoDomainException(
            f"Could not derive a Protean domain from {domain_module!r}"
        )
    domain.init()
    live_ir = IRBuilder(domain).build()
    domain_checksum: str = live_ir["checksum"]

    if domain_checksum == stored_checksum:
        status = StalenessStatus.FRESH
    else:
        status = StalenessStatus.STALE

    return StalenessResult(
        status=status,
        domain_checksum=domain_checksum,
        stored_checksum=stored_checksum,
        ir_file=ir_path.resolve(),
    )


def staleness_diagnostic(
    result: StalenessResult, *, domain_module: str
) -> Diagnostic | None:
    """Return the ``IR_STALE`` coded diagnostic for a stale result, else ``None``.

    The diagnostic carries the stable ``IR_STALE`` code. Its
    ``resolving_operation`` names the command that clears it,
    ``protean-check-staleness --fix``.

    A ``None`` return means only that the result is not ``STALE``. ``NO_IR``
    and ``VERSION_MISMATCH`` also call for ``protean-check-staleness --fix``.
    A caller handles them from ``result.status``, because they have their own
    reporting.
    """
    if result.status != StalenessStatus.STALE:
        return None
    return build_diagnostic(
        DiagnosticCode.IR_STALE,
        element=domain_module,
        message=(
            f"Materialized IR for {domain_module} is stale. The domain has "
            "changed since it was last generated."
        ),
    )
