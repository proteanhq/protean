"""Pre-commit hook entry points that check a downstream project's materialized IR."""

# ``pyproject.toml`` registers each hook function as a console script.
# ``.pre-commit-hooks.yaml`` refers to each script. A downstream project runs
# the hooks with ``repo: local`` and ``language: system``. The hooks then run
# in the project's own environment, where its domain modules import. For a
# remote ``repo:``, pre-commit installs the hooks in an isolated virtualenv.
# The domain modules do not import there.

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import Any

from protean.cli.result import stdout_to_stderr
from protean.exceptions import ConfigurationError, NoDomainException
from protean.ir.diff import (
    CompatibilityReport,
    breaking_change_messages,
    classify_changes,
    diff_ir,
)
from protean.ir.git import GitError
from protean.ir.staleness import StalenessStatus, check_staleness


def _resolve_domains(
    args: argparse.Namespace,
    config: Any,
) -> list[tuple[str, Path]]:
    """Return the ``(domain_module, protean_dir)`` pairs to check.

    An explicit ``--domain`` gives one pair. Otherwise the ``[domains]`` table
    in ``config.toml`` gives one pair per domain, with each domain's IR under
    ``<base_dir>/<name>/``. With neither, the function prints an error and
    exits 1.
    """
    base_dir = Path(args.dir)

    if args.domain:
        return [(args.domain, base_dir)]

    if config.domains:
        return [(module, base_dir / name) for name, module in config.domains.items()]

    print(
        "Error: No --domain argument and no [domains] section in config.toml.\n"
        "Provide --domain or add a [domains] table to .protean/config.toml.",
        file=sys.stderr,
    )
    raise SystemExit(1)


def _load_live_ir(domain_path: str) -> dict[str, Any]:
    """Return the live IR of the domain at ``domain_path``, or exit 1 with a printed error."""
    from protean.utils.domain_discovery import derive_domain  # noqa: PLC0415

    try:
        with stdout_to_stderr():
            domain = derive_domain(domain_path)
    except NoDomainException as exc:
        print(f"Error loading domain: {exc.args[0]}", file=sys.stderr)
        raise SystemExit(1) from exc

    if domain is None:
        print(
            f"Error loading domain: could not derive a Protean domain from {domain_path!r}",
            file=sys.stderr,
        )
        raise SystemExit(1)

    try:
        with stdout_to_stderr():
            domain.init()
            return domain.to_ir()
    except Exception as exc:
        print(f"Error generating IR: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


def _regenerate_ir(domain_module: str, protean_dir: Path) -> dict[str, Any]:
    """Write the live IR as a canonical baseline to ``protean_dir/ir.json``, and return it.

    The baseline leaves out the volatile ``generated_at`` timestamp. A
    regeneration then changes the file only when the domain contract changes.
    The returned IR keeps ``generated_at``.
    """
    from protean.ir.builder import IRBuilder  # noqa: PLC0415
    from protean.ir.constants import canonical_ir_json  # noqa: PLC0415
    from protean.utils.domain_discovery import derive_domain  # noqa: PLC0415

    with stdout_to_stderr():
        domain = derive_domain(domain_module)
    if domain is None:
        raise SystemExit(f"Could not derive a Protean domain from {domain_module!r}")
    with stdout_to_stderr():
        domain.init()
        live_ir = IRBuilder(domain).build()

    protean_dir.mkdir(parents=True, exist_ok=True)
    ir_path = protean_dir / "ir.json"
    ir_path.write_text(canonical_ir_json(live_ir) + "\n", encoding="utf-8")
    return live_ir


def _git_add(path: Path) -> None:
    try:
        subprocess.run(
            ["git", "add", str(path)],
            capture_output=True,
            check=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError) as exc:
        print(
            f"Warning: could not stage {path}: {exc}",
            file=sys.stderr,
        )


def _build_staleness_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="protean-check-staleness",
        description="Block commit if .protean/ir.json is stale.",
    )
    parser.add_argument(
        "--domain",
        "-d",
        default=None,
        help=(
            "Path to the domain module (e.g. 'my_app.domain'). "
            "Optional when [domains] is configured in config.toml."
        ),
    )
    parser.add_argument(
        "--dir",
        default=".protean",
        help="Path to the .protean/ directory (default: .protean)",
    )
    parser.add_argument(
        "--fix",
        "-f",
        action="store_true",
        default=False,
        help=(
            "Auto-regenerate stale IR as a canonical baseline (sorted keys, no "
            "volatile 'generated_at'; same output as 'ir show --canonical') and "
            "stage the updated file."
        ),
    )
    return parser


def _check_staleness_single(
    domain_module: str,
    protean_dir: Path,
    *,
    fix: bool,
    config: Any,
) -> bool:
    """Return whether the IR of ``domain_module`` is fresh or was regenerated."""
    try:
        with stdout_to_stderr():
            result = check_staleness(domain_module, protean_dir, config=config)
    except NoDomainException as exc:
        print(f"Error ({domain_module}): {exc.args[0]}", file=sys.stderr)
        return False
    except Exception as exc:  # noqa: BLE001 - hook boundary: loading user code can raise anything
        print(f"Error ({domain_module}): {exc}", file=sys.stderr)
        return False

    if result.status == StalenessStatus.FRESH:
        return True

    target_path = protean_dir / "ir.json"

    if fix:
        try:
            _regenerate_ir(domain_module, protean_dir)
        except Exception as exc:  # noqa: BLE001 - hook boundary: report any IR build failure
            print(
                f"Error: failed to regenerate IR for {domain_module}: {exc}",
                file=sys.stderr,
            )
            return False
        _git_add(target_path)
        print(
            f"Fixed: regenerated {target_path} for {domain_module}",
            file=sys.stderr,
        )
        return True

    if result.status == StalenessStatus.STALE:
        print(
            f"IR is stale for {domain_module}: the domain has changed since "
            "last materialization.",
            file=sys.stderr,
        )
        if result.stored_checksum:
            print(f"  stored:  {result.stored_checksum[:16]}...", file=sys.stderr)
        if result.domain_checksum:
            print(f"  current: {result.domain_checksum[:16]}...", file=sys.stderr)
    elif result.status == StalenessStatus.VERSION_MISMATCH:
        print(
            f"IR schema version mismatch for {domain_module}: the baseline was "
            f"built against schema {result.stored_version}, but the current "
            f"schema is {result.current_version}.",
            file=sys.stderr,
        )
    else:
        print(
            f"No materialized IR found in '{target_path}'.",
            file=sys.stderr,
        )

    print(
        f"\nRun `protean ir show --domain {domain_module} --canonical > "
        f"{target_path}` to update, or use --fix to auto-regenerate.",
        file=sys.stderr,
    )
    return False


def check_staleness_hook() -> None:
    """Run the ``protean-check-staleness`` pre-commit hook and exit.

    Checks that the materialized IR under ``.protean/`` matches the live domain.
    With ``--domain`` it checks that one domain. Without it, it checks every
    domain in the ``[domains]`` table of ``.protean/config.toml``. With ``--fix``
    it regenerates stale or missing IR and stages the file with git.

    Raises:
        SystemExit: Always. Code 0 when every IR is fresh, when ``--fix``
            regenerated it, or when ``staleness.enabled = false`` in
            ``config.toml``. Code 1 when any IR is stale or missing without
            ``--fix``, when ``--fix`` fails, when a domain cannot be loaded, or
            when ``config.toml`` is invalid or names no domain to check.
    """
    from protean.ir.config import load_config  # noqa: PLC0415

    parser = _build_staleness_parser()
    args = parser.parse_args()

    try:
        config = load_config(args.dir)
    except ValueError as exc:
        print(f"Error: Invalid .protean/config.toml: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    if not config.staleness_enabled:
        raise SystemExit(0)

    domains = _resolve_domains(args, config)

    all_ok = True
    for domain_module, protean_dir in domains:
        ok = _check_staleness_single(
            domain_module, protean_dir, fix=args.fix, config=config
        )
        if not ok:
            all_ok = False

    raise SystemExit(0 if all_ok else 1)


def _build_compat_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="protean-check-compat",
        description="Block commit if breaking IR changes are detected.",
    )
    parser.add_argument(
        "--domain",
        "-d",
        default=None,
        help=(
            "Path to the domain module (e.g. 'my_app.domain'). "
            "Optional when [domains] is configured in config.toml."
        ),
    )
    parser.add_argument(
        "--base",
        "-b",
        default="HEAD",
        help=(
            "Git commit/branch/tag to load the baseline .protean/ir.json from "
            "(default: HEAD)"
        ),
    )
    parser.add_argument(
        "--dir",
        default=".protean",
        help="Path to the .protean/ directory (default: .protean)",
    )
    parser.add_argument(
        "--current-version",
        default=None,
        help=(
            "The version you are releasing (e.g. 2.3). Removing a deprecated "
            "element or field passes once this version reaches its 'removal' "
            "version, unless the removal causes another breaking change. "
            "Without it, 'deprecated' does not make the removal pass. Only "
            "numeric segments are compared, so leave out a 'v' prefix."
        ),
    )
    return parser


def _check_compat_single(
    domain_module: str,
    protean_dir: Path,
    *,
    base: str,
    config: Any,
    current_version: str | None = None,
) -> bool:
    """Return whether the IR changes of ``domain_module`` let the commit pass.

    A baseline that cannot be loaded or compared fails the check. Breaking
    changes fail it unless ``strictness`` is ``"warn"``.
    """
    from protean.ir.git import load_ir_from_commit  # noqa: PLC0415

    ir_path = PurePosixPath(protean_dir, "ir.json").as_posix()
    try:
        baseline_ir = load_ir_from_commit(base, ir_path)
    except GitError as exc:
        print(
            f"Error loading baseline IR for {domain_module}: {exc}",
            file=sys.stderr,
        )
        return False

    current_ir = _load_live_ir(domain_module)

    try:
        result = diff_ir(baseline_ir, current_ir, current_version=current_version)
        report = classify_changes(
            result, baseline_ir, current_ir, current_version=current_version
        )
    except ConfigurationError as exc:
        print(
            f"Error comparing IR for {domain_module}: {exc} "
            f"Fix {ir_path} at {base} by hand, or regenerate it.",
            file=sys.stderr,
        )
        return False

    if config.exclude:
        report.breaking_changes = [
            c for c in report.breaking_changes if not config.is_excluded(c.element_fqn)
        ]

    # Two equal entries can still break, when an older schema version records them
    # with another meaning. The raw diff omits that break, and the report holds it.
    if report.is_breaking or result["summary"].get("has_breaking_changes", False):
        return _report_breaking(domain_module, result, report, config)

    return True


def _report_breaking(
    domain_module: str,
    result: dict[str, Any],
    report: CompatibilityReport,
    config: Any,
) -> bool:
    """Print the breaking changes and return whether strictness lets them pass."""
    # The contract list is not filtered by `exclude`, so a published event's
    # break can block the commit after the report's copy was excluded.
    messages = breaking_change_messages(result, report)
    if messages:
        print(f"Breaking IR changes detected for {domain_module}:", file=sys.stderr)
        for message in messages:
            print(f"  ! {message}", file=sys.stderr)

    if config.strictness == "warn":
        print(
            "\n(strictness=warn, so the commit is not blocked)",
            file=sys.stderr,
        )
        return True

    return False


def check_compat_hook() -> None:
    """Run the ``protean-check-compat`` pre-commit hook and exit.

    Compares the live IR with the ``ir.json`` committed at ``--base`` (default
    ``HEAD``) and prints any breaking changes. With ``--domain`` it checks that
    one domain. Without it, it checks every domain in the ``[domains]`` table of
    ``.protean/config.toml``. ``compatibility.strictness`` in ``config.toml``
    sets the outcome: ``"off"`` skips the check, ``"warn"`` prints breaking
    changes without blocking, and ``"strict"`` blocks on them. In every domain,
    ``deprecated`` makes the removal of an element or field safe only when
    ``--current-version`` has reached its ``removal`` version.

    Raises:
        SystemExit: Always. Code 0 when there are no breaking changes, or when
            strictness is ``"off"`` or ``"warn"``. Code 1 when breaking changes
            are found under ``"strict"``, when the baseline cannot be loaded or
            compared (under ``"strict"`` or ``"warn"``), when a domain cannot be
            loaded, or when ``config.toml`` is invalid or names no domain to
            check.
    """
    from protean.ir.config import load_config  # noqa: PLC0415

    parser = _build_compat_parser()
    args = parser.parse_args()

    try:
        config = load_config(args.dir)
    except ValueError as exc:
        print(f"Error: Invalid .protean/config.toml: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    if config.strictness == "off":
        raise SystemExit(0)

    domains = _resolve_domains(args, config)

    all_ok = True
    for domain_module, protean_dir in domains:
        ok = _check_compat_single(
            domain_module,
            protean_dir,
            base=args.base,
            config=config,
            current_version=(args.current_version or "").strip() or None,
        )
        if not ok:
            all_ok = False

    raise SystemExit(0 if all_ok else 1)
