"""Plain functions for the framework operations that the MCP server exposes.

A read tool finds the domain from the process working directory, as the CLI
does. An optional ``domain`` path overrides it.

``validate``, ``check`` and ``introspect`` load the domain in a new process on
every call, so each answer reflects the files on disk at that call. The calling
process never imports the domain's modules.
"""

from __future__ import annotations

import contextlib
import difflib
import importlib.machinery
import json
import multiprocessing
import os
import pickle
import site
import sys
import sysconfig
from collections.abc import Callable
from pathlib import Path
from types import CodeType, ModuleType
from typing import TYPE_CHECKING, Any, TypedDict

# This import loads the ``protean.cli`` package. The module imports no MCP SDK,
# so it imports and unit-tests without the ``mcp`` extra.
from protean.cli.result import stdout_to_stderr
from protean.exceptions import NoDomainException
from protean.utils.domain_discovery import (
    _find_module_paths,
    _find_top_level_name,
    derive_domain,
)
from protean.utils.logging import configure_logging

if TYPE_CHECKING:
    from multiprocessing.connection import Connection

    from protean.domain import Domain


class McpToolError(Exception):
    """A tool could not complete, and the server shows the message to the caller as an error result.

    The domain would not load, an input was invalid, or an operation failed.
    The server in :mod:`protean.mcp.server` shows the caller the message of
    this class only. A framework-wide ``ProteanException`` handler would catch
    a ``ProteanException`` subclass before the server sees it. So the class
    subclasses ``Exception``.
    """


def _resolve_path(value: str | None, kind: str) -> str:
    """Return ``value``, or the ``"."`` default of ``protean check`` only when ``value`` is ``None``.

    An empty or blank string raises ``McpToolError``. Treated as the default,
    it would make the tool discover or write into the wrong place with no
    warning.
    """
    if value is None:
        return "."
    if not value.strip():
        raise McpToolError(f"The {kind} path must not be empty.")
    return value


class ValidateResult(TypedDict):
    """The ``validate`` tool's result: a go/no-go verdict over a domain."""

    domain: str
    valid: bool
    status: str
    errors: list[dict[str, Any]]
    counts: dict[str, int]


class ExplainResult(TypedDict):
    """The ``explain`` tool's result: one diagnostic code's registry metadata.

    ``resolution`` holds the wire form of the command that clears the
    diagnostic. Its keys are ``command``, ``args`` and ``display``. It is
    ``None`` when no command clears the diagnostic.

    ``teaching_skills`` names the DX-pack skills that teach the code. The key
    is always present. Its value is ``[]`` for a code that no skill teaches
    and for a stripped pack. ``build_diagnostic`` leaves out its own
    ``teaching_skills`` key when the list is empty.
    """

    code: str
    category: str
    level: str
    meaning: str
    rationale: str
    fix: str
    kind: str
    resolution: dict[str, Any] | None
    teaching_skills: list[str]


def _derive(domain: str | None) -> Domain:
    """Return the discovered domain, without ``init()``, for ``check`` and ``validate``.

    [`Domain.check`][protean.domain.Domain.check] prepares the domain itself,
    so these tools skip ``init()`` the same way ``protean check`` does.
    """
    path = _resolve_path(domain, "domain")
    try:
        with stdout_to_stderr():
            derived = derive_domain(path)
    except NoDomainException as exc:
        raise McpToolError(f"Error loading Protean domain: {exc.args[0]}") from exc
    except Exception as exc:
        # ``derive_domain`` imports the user's domain module, and a broken module
        # raises a ``SyntaxError`` or any other error at module top level. The
        # tool error shows the caller the real reason in place of a hidden
        # server crash.
        raise McpToolError(f"Error loading Protean domain: {exc}") from exc
    assert derived is not None
    return derived


def _load(domain: str | None) -> Domain:
    """Return the discovered domain after ``init()``, for ``introspect``.

    [`Domain.to_ir`][protean.domain.Domain.to_ir] requires an initialised
    domain. The CLI's ``load_domain_ir`` calls ``init()`` the same way.
    """
    derived = _derive(domain)
    try:
        with stdout_to_stderr():
            derived.init()
    except Exception as exc:
        raise McpToolError(f"Error initialising Protean domain: {exc}") from exc
    return derived


def _check_in_process(domain: str) -> dict[str, Any]:
    """Return the ``check`` report for the domain, loaded in the calling process."""
    derived = _derive(domain)
    try:
        # ``check`` prepares the domain and imports the rest of its package. A
        # broken sibling module raises here, so the tool reports it like a load
        # error.
        with stdout_to_stderr():
            return derived.check()
    except Exception as exc:
        raise McpToolError(f"Error checking Protean domain: {exc}") from exc


def _introspect_in_process(domain: str) -> dict[str, Any]:
    """Return the IR of the domain, loaded and initialised in the calling process."""
    derived = _load(domain)
    try:
        # Building the IR imports and runs any ``[lint].rules`` callables.
        with stdout_to_stderr():
            return derived.to_ir()
    except Exception as exc:
        raise McpToolError(f"Error introspecting Protean domain: {exc}") from exc


def _cached_roots() -> list[Path]:
    """Return the resolved standard library, site-packages and ``protean`` folders.

    The user site-packages folder (``site.getusersitepackages()``) is left out.
    """
    paths = sysconfig.get_paths()
    library_dirs = [
        paths["stdlib"],
        paths["platstdlib"],
        paths["purelib"],
        paths["platlib"],
        *site.getsitepackages(),
    ]
    protean_dir = str(Path(__file__).parent.parent)
    return [Path(root).resolve() for root in [*library_dirs, protean_dir]]


def _is_under(path: Path, roots: list[Path]) -> bool:
    return any(path.is_relative_to(root) for root in roots)


def _holds_cached_root(folder: Path, cached_roots: list[Path]) -> bool:
    """Return whether *folder* is a cached root or contains one.

    Such a folder is never a source root, because every library in the cached root
    would then compile from source.
    """
    return any(root.is_relative_to(folder) for root in cached_roots)


def _loaded_package_folders(top_level: str | None) -> list[Path]:
    """Return the resolved folders in the ``__path__`` of the loaded package *top_level*.

    The list is empty when the module is not loaded, when it is not a package, or
    when its ``__path__`` cannot be read. It is also empty for a ``__path__`` that is
    an iterator. It leaves out an entry that is not a string or that cannot be
    resolved.
    """
    module = sys.modules.get(top_level) if top_level else None
    locations: Any
    try:
        if type(module) is ModuleType:
            # Attribute access would run the ``__getattr__`` of a plain module, and
            # that function can import and so call the patched loader again.
            locations = vars(module).get("__path__")
        else:
            # A package can replace itself in ``sys.modules`` with an object that
            # computes ``__path__``. The import system reads the attribute too.
            locations = getattr(module, "__path__", None)
        # The import system needs the entries of an iterator, and ``list`` would
        # use them up.
        entries = [] if iter(locations) is locations else list(locations)
    except Exception:  # noqa: BLE001 - reading the path can run the package's code
        return []
    folders = []
    for entry in entries:
        if not isinstance(entry, str):
            continue
        # ``resolve`` raises ``ValueError`` for a null character, ``OSError`` for a
        # relative entry when the current folder was deleted, and ``RuntimeError``
        # for a symlink loop before Python 3.13.
        with contextlib.suppress(OSError, RuntimeError, ValueError):
            folders.append(Path(entry).resolve())
    return folders


def _source_roots(domain: str, cached_roots: list[Path]) -> list[Path]:
    """Return the installed folders and files that hold the selected domain.

    Each is the entry directly inside the innermost cached root that contains the
    domain module: a package folder, a folder without ``__init__.py``, or a module
    file. When the domain's top-level name lies in a deeper folder that is already on
    ``sys.path``, the source root is the top-level package, or that folder for a
    top-level module. The list is empty when the domain lies outside every cached
    root.

    The lookup imports nothing. It reads the ``__path__`` of the top-level package
    only when that package is already loaded, so the list otherwise leaves out a
    folder that the package adds when it runs. It never reads the ``__path__`` of a
    subpackage.
    """
    # The lookup below puts the domain's own import folder on ``sys.path``, so the
    # folders are read first.
    search_folders = {Path(folder).resolve() for folder in sys.path}
    source_roots = []
    for top_level, module_path in _find_module_paths(domain):
        # The standard library folder can contain ``site-packages``, so the
        # innermost root is the one the domain is installed in.
        containing = [root for root in cached_roots if root in module_path.parents]
        if not containing:
            continue
        innermost = max(containing, key=lambda root: len(root.parts))
        import_folder = top_level.parent
        if import_folder in search_folders and innermost in import_folder.parents:
            # Traversal of a top-level module's domain imports the rest of its folder.
            entry = import_folder if top_level.is_file() else top_level
        else:
            entry = innermost / module_path.relative_to(innermost).parts[0]
        if not _holds_cached_root(entry, cached_roots):
            source_roots.append(entry)
    return source_roots


def _import_sources_without_bytecode_cache(domain: str) -> None:
    """Make later imports compile the project and the selected domain from source.

    CPython accepts a ``.pyc`` when the source's size and whole-second mtime
    match. An edit that keeps the size and lands in the same second as the
    last write would then load the old code. Modules under ``_cached_roots``
    keep their cache, except every module under ``_source_roots`` or in a folder
    that ``_loaded_package_folders`` returns for the domain's top-level package. A
    returned folder that is a cached root or contains one does not count.
    Compiling every module under ``_cached_roots`` from source costs about a
    second per call.
    ``PROTEAN_DOMAIN`` selects the domain when it is set, and ``domain``
    selects it otherwise.
    """
    cached_roots = _cached_roots()
    source_roots = _source_roots(domain, cached_roots)
    # This lookup must run after ``_source_roots``, which reads ``sys.path``. The
    # lookup can put the domain's import folder there.
    top_level = _find_top_level_name(domain)
    loader = importlib.machinery.SourceFileLoader
    load_cached = loader.get_code

    def in_loaded_package(module_file: Path) -> bool:
        # A package can change its ``__path__`` at any point in its ``__init__.py``,
        # so each call reads it again.
        return any(
            module_file.is_relative_to(folder)
            and not _holds_cached_root(folder, cached_roots)
            for folder in _loaded_package_folders(top_level)
        )

    def get_code(
        self: importlib.machinery.SourceFileLoader, fullname: str
    ) -> CodeType | None:
        path = self.get_filename(fullname)
        resolved = Path(path).resolve()
        if (
            _is_under(resolved, cached_roots)
            and not _is_under(resolved, source_roots)
            and not in_loaded_package(resolved)
        ):
            return load_cached(self, fullname)
        return self.source_to_code(self.get_data(path), path)

    # Path finders and ``importlib.util.spec_from_file_location``, which domain
    # traversal uses, both build this class, so the patch covers both routes.
    setattr(loader, "get_code", get_code)


# Seconds the parent waits for the child to exit after the child sends its
# result. A domain that starts a non-daemon thread at import keeps the child
# alive, so the parent kills it after this wait.
_CHILD_EXIT_WAIT_SECONDS = 5.0


def _child_main(
    conn: Connection,
    operation: Callable[[str], dict[str, Any]],
    domain: str,
    pickled_log_kwargs: bytes,
) -> None:
    """Run ``operation`` in the child and send ``("ok", json)`` or ``("error", message)`` to the parent.

    The child calls ``configure_logging`` with the unpickled
    ``pickled_log_kwargs`` before ``operation`` imports the domain.

    The result travels as JSON text, so the parent never unpickles an object
    whose class lives in a domain or lint rule module.
    """
    # The child inherits the server's stdout, which carries the MCP messages.
    # Pointing file descriptor 1 at stderr for the child's whole life keeps
    # every write off that channel, including one from an ``atexit`` callback
    # or from a dictConfig handler on ``ext://sys.stdout``.
    os.dup2(2, 1)
    message = _child_result(operation, domain, pickled_log_kwargs)
    conn.send(message)
    conn.close()


def _configure_child_logging(pickled_log_kwargs: bytes) -> None:
    try:
        configure_logging(**pickle.loads(pickled_log_kwargs))
    except Exception as exc:
        # ``dictConfig`` raises a ``ValueError`` that names the failing entry and
        # keeps the reason, such as a broken filter module, in its cause.
        reason = f"{exc}: {exc.__cause__}" if exc.__cause__ else str(exc)
        raise McpToolError(f"Error configuring logging: {reason}") from exc
    except SystemExit as exc:
        raise McpToolError(
            f"Error configuring logging: the code called sys.exit({exc.code!r})"
        ) from exc


def _child_result(
    operation: Callable[[str], dict[str, Any]],
    domain: str,
    pickled_log_kwargs: bytes,
) -> tuple[str, str]:
    try:
        # The lookup of the domain can run an installed import finder, so an exit
        # there is reported like one in the domain's code. Unpickling the logging
        # arguments, or applying a dictConfig, can import a project module, so the
        # bytecode patch comes before the logging setup.
        _import_sources_without_bytecode_cache(domain)
        _configure_child_logging(pickled_log_kwargs)
        result = operation(domain)
    except McpToolError as exc:
        return ("error", str(exc))
    except SystemExit as exc:
        return (
            "error",
            f"Error running Protean domain code: the code called sys.exit({exc.code!r})",
        )
    # ``to_ir`` serialises the IR as JSON for its checksum, so a lint rule value
    # that JSON cannot carry raises there, inside ``operation``.
    return ("ok", json.dumps(result))


def _in_fresh_process(
    operation: Callable[[str], dict[str, Any]],
    domain: str | None,
    log_kwargs: dict[str, Any],
) -> dict[str, Any]:
    """Run ``operation`` on the domain in a new process and return its result.

    A long-lived server process keeps every module it imports. A new process
    imports the domain from the files as they are now. ``spawn`` starts the
    child from a clean interpreter: ``fork`` would copy the parent's
    ``sys.modules``, and the default start method differs by platform. The
    child gets the parent's working directory and a copy of ``sys.path``. It
    inherits no logging setup, so ``log_kwargs`` carries the arguments for its
    own ``configure_logging`` call.
    """
    path = _resolve_path(domain, "domain")
    # ``spawn`` unpickles the process arguments before ``_child_main`` runs. A
    # callable in ``log_kwargs`` would import its module there, while stdout still
    # carries the MCP messages. As bytes, the arguments stay pickled until
    # ``_child_main`` has redirected stdout.
    try:
        pickled_log_kwargs = pickle.dumps(log_kwargs)
    except Exception as exc:
        # The exception type varies with the value and the Python version: a local
        # function, a lambda and an open stream do not all raise ``PicklingError``.
        raise McpToolError(
            "Error configuring logging: a setting cannot be pickled for the "
            f"domain process: {exc}"
        ) from exc
    context = multiprocessing.get_context("spawn")
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(
        target=_child_main, args=(sender, operation, path, pickled_log_kwargs)
    )
    process.start()
    # The parent closes its copy of the sending end, so ``recv`` raises
    # ``EOFError`` when the child dies before it sends.
    sender.close()
    try:
        status, payload = receiver.recv()
    except EOFError:
        raise McpToolError(
            "Error running Protean domain code: the domain process ended before "
            "it returned a result."
        ) from None
    finally:
        receiver.close()
        process.join(_CHILD_EXIT_WAIT_SECONDS)
        if process.is_alive():
            process.kill()
            process.join()
    if status == "error":
        raise McpToolError(payload)
    result: dict[str, Any] = json.loads(payload)
    return result


# ``build_server`` binds ``log_kwargs`` to these private versions. The SDK builds
# each tool's input schema from the public signature, so a ``log_kwargs``
# parameter there would let the calling agent change the server's logging.
def _check(domain: str | None = None, *, log_kwargs: dict[str, Any]) -> dict[str, Any]:
    return _in_fresh_process(_check_in_process, domain, log_kwargs)


def _validate(
    domain: str | None = None, *, log_kwargs: dict[str, Any]
) -> ValidateResult:
    report = _check(domain, log_kwargs=log_kwargs)
    return {
        "domain": report["domain"],
        "valid": report["counts"]["errors"] == 0,
        "status": report["status"],
        "errors": report["errors"],
        "counts": report["counts"],
    }


def _introspect(
    domain: str | None = None, *, log_kwargs: dict[str, Any]
) -> dict[str, Any]:
    return _in_fresh_process(_introspect_in_process, domain, log_kwargs)


def check(domain: str | None = None) -> dict[str, Any]:
    """Run the full diagnostic report over the domain.

    Returns the [`Domain.check`][protean.domain.Domain.check] report verbatim:
    ``domain``, ``status``, ``errors``, ``diagnostics``, and ``counts``. The
    domain loads in a new process, so the report reflects the current files.
    """
    return _check(domain, log_kwargs={})


def validate(domain: str | None = None) -> ValidateResult:
    """Answer whether the domain loads and has no error-level finding.

    The tool runs the same [`Domain.check`][protean.domain.Domain.check] as
    ``check`` and keeps the fields an agent needs for a go / no-go decision.
    ``valid`` is ``True`` when ``counts["errors"]`` is 0. That count also
    holds error-level diagnostics, which ``errors`` does not list.
    """
    return _validate(domain, log_kwargs={})


def introspect(domain: str | None = None) -> dict[str, Any]:
    """Return the domain's Intermediate Representation.

    The IR ([`Domain.to_ir`][protean.domain.Domain.to_ir]) is the complete
    topology of the domain: its elements, their fields, and how they connect.
    The domain loads in a new process, so the IR reflects the current files.
    """
    return _introspect(domain, log_kwargs={})


def explain(code: str) -> ExplainResult:
    """Explain one diagnostic code from the diagnostics registry.

    Returns the registry metadata for ``code``: its ``category``, ``level``,
    ``meaning``, ``rationale``, ``fix``, ``kind``, the ``resolution`` command
    when one clears the diagnostic, and ``teaching_skills`` (the DX-pack skills
    that teach it, ``[]`` when none do). An unknown code raises
    :exc:`McpToolError` naming the closest known codes.
    """
    # The local import keeps the tools module cheap to import: the diagnostics
    # subsystem loads only when a caller explains a code.
    from protean.ir.diagnostics import (  # noqa: PLC0415
        REGISTRY,
        DiagnosticCode,
        resolve,
    )

    normalized = code.strip().upper()
    try:
        resolved_code = DiagnosticCode(normalized)
    except ValueError as exc:
        known = sorted(c.value for c in REGISTRY)
        suggestions = difflib.get_close_matches(normalized, known, n=5)
        hint = f" Did you mean: {', '.join(suggestions)}?" if suggestions else ""
        raise McpToolError(f"Unknown diagnostic code {code!r}.{hint}") from exc

    meta = resolve(resolved_code)

    # Imported here for the same reason as the diagnostics import above.
    # ``diagnostic_code_skills()`` returns ``{}`` in place of raising when the
    # pack is stripped or broken. The call therefore needs no guard.
    from protean.dx import pack  # noqa: PLC0415

    teaching_skills = list(pack.diagnostic_code_skills().get(resolved_code.value, []))

    return {
        "code": resolved_code.value,
        "category": meta.category,
        "level": meta.level,
        "meaning": meta.meaning,
        "rationale": meta.rationale,
        "fix": meta.fix,
        "kind": meta.kind,
        "resolution": dict(meta.resolution.as_wire()) if meta.resolution else None,
        "teaching_skills": teaching_skills,
    }


def scaffold(
    element: str,
    name: str,
    project: str | None = None,
    apply: bool = False,
) -> dict[str, Any]:
    """Plan a new element slice, and write it only when ``apply`` is true.

    By default the tool changes nothing. It returns the rendered preview and
    the structured create-only change plan from the scaffold core. It writes
    only when called with ``apply=True``. MCP clients usually show a tool
    call's arguments to the human for approval, so that flag is the caller's
    explicit consent to write.

    ``element`` is the element type, and ``"aggregate"`` is the only type
    supported. ``name`` is the element name, such as ``"Order"``. ``project``
    is the project root, the directory that holds ``src/``, and defaults to the
    working directory.
    """
    # Imported from the scaffold package here, as in ``protean add``. The
    # package re-exports these names and imports no ``copier``, so preview and
    # apply work without the scaffold extra.
    from protean.scaffold import (  # noqa: PLC0415
        AddPlanError,
        ApplyError,
        ConfigOperation,
        apply_plan,
        plan_add_slice,
        render_preview,
    )

    project_path = _resolve_path(project, "project")
    try:
        plan = plan_add_slice(project_path, element, name)
    except AddPlanError as exc:
        raise McpToolError(str(exc)) from exc

    # A config operation sets a ``domain.toml`` key and has no file path, so
    # ``files`` leaves it out. Every other operation of a create-only slice
    # carries one.
    files = [op.path for op in plan.operations if not isinstance(op, ConfigOperation)]
    result: dict[str, Any] = {
        "applied": False,
        "element": element,
        "name": name,
        "files": files,
        "plan": plan.to_dict(),
        "preview": render_preview(plan),
    }

    if not apply:
        return result

    try:
        written = apply_plan(project_path, plan)
    except ApplyError as exc:
        raise McpToolError(str(exc)) from exc

    result["applied"] = True
    result["written"] = list(written)
    return result
