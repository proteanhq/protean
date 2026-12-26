"""Plan the files of a new element slice for ``protean add``."""

from __future__ import annotations

import ast
import keyword
from pathlib import Path

from protean.scaffold.change_plan import ChangePlan
from protean.scaffold.slice_generator import (
    IRField,
    SliceElement,
    SliceFragment,
    SliceGeneratorError,
    generate_slice_plan,
    split_words,
)

__all__ = ["SUPPORTED_ELEMENT_TYPES", "AddPlanError", "plan_add_slice"]

SUPPORTED_ELEMENT_TYPES = ("aggregate",)


class AddPlanError(Exception):
    """A planning failure that the user can fix.

    Examples are an unsupported element type, a bad name, or a project the
    planner cannot resolve. The CLI prints the message with a usage exit code.
    """


def plan_add_slice(project_path: str, element_type: str, name: str) -> ChangePlan:
    """Plan the files of one element slice, without touching any file.

    The CLI applies the plan. Under ``--dry-run``, the CLI renders it instead.

    For an aggregate, the slice holds the aggregate and its identity type, its
    create command, its created event, the command handler, and a projection
    with its projector.
    The projector handles the created event, so ``protean verify`` passes on
    the applied slice. The aggregate is split into a generated base and a
    hand-owned subclass (ADR-0035), so a later run of ``add`` never overwrites
    hand-written logic.

    The class name is the PascalCase form of ``name`` and the slug the
    snake_case form, so ``OrderItem``, ``orderItem`` and ``order_item`` all
    plan the same slice.

    Args:
        project_path: The project root, which holds ``src/``.
        element_type: Must be ``"aggregate"``, the only supported type.
        name: The element name, such as ``"Order"``. It must be a valid Python
            identifier.

    Returns:
        A plan of :class:`CreateFileOperation` entries under
        ``src/<package>/<slug>/``, in the project layout of ADR-0030.

    Raises:
        AddPlanError: The element type is unsupported, the name is not a valid
            identifier or derives no valid class name and slug, or the
            generator rejects the name for the slice. Also raised when the
            project cannot be resolved: no ``src/<package>/domain.py``, more
            than one candidate, or a ``domain.py`` that does not construct a
            ``Domain``. Also raised when the project's configuration does not
            load or holds identity settings the generator cannot use.
    """
    normalized_type = element_type.lower()
    if normalized_type not in SUPPORTED_ELEMENT_TYPES:
        supported = ", ".join(SUPPORTED_ELEMENT_TYPES)
        raise AddPlanError(
            f"Unsupported element type {element_type!r}. Supported: {supported}."
        )

    if not name.isidentifier():
        raise AddPlanError(
            f"Invalid name {name!r}: an element name must be a valid Python "
            "identifier (letters, digits, and underscores; not starting with a "
            "digit)."
        )

    # The slug is the name of the slice directory and the prefix of the id
    # field. ``OrderItem`` gives ``order_item/``.
    words = split_words(name)
    if not words:
        raise AddPlanError(
            f"Invalid name {name!r}: an element name must contain at least one "
            "letter or digit."
        )
    class_name = "".join(word[:1].upper() + word[1:] for word in words)
    slug = "_".join(word.lower() for word in words)

    # A name like ``_2fa`` is a valid identifier, but its words are not. The
    # class and the variable would both be ``2fa``, which does not compile.
    if not class_name.isidentifier() or not slug.isidentifier():
        raise AddPlanError(
            f"Invalid name {name!r}: it derives the class {class_name!r} and the "
            f"module variable {slug!r}, which are not valid Python names. Start "
            "each word with a letter or an underscore."
        )

    # ``str.isidentifier`` accepts a Python keyword, which cannot name a class or
    # a variable (``class None:``, ``for = cls(...)``). ``None`` gives class
    # ``None`` and ``class`` gives slug ``class``, so both names are checked.
    if keyword.iskeyword(class_name) or keyword.iskeyword(slug):
        raise AddPlanError(
            f"Invalid name {name!r}: it derives a Python keyword "
            f"(class {class_name!r}, module variable {slug!r}), so the generated "
            "slice would not compile. Choose a name that is not a keyword."
        )

    # The generated code never names the domain variable. Resolving it still
    # refuses a project whose ``domain.py`` binds no ``Domain``.
    package, _ = _resolve_project(project_path)

    # The fragment leaves out the read side, so the shared generator (ADR-0041)
    # derives the default projection and projector.
    name_field = IRField(kind="standard", type="String", required=True, max_length=100)
    id_field = IRField(kind="standard", type="String", required=True)
    fragment = SliceFragment(
        aggregate=SliceElement(name=class_name, fields={"name": name_field}),
        command=SliceElement(name=f"Create{class_name}", fields={"name": name_field}),
        event=SliceElement(
            name=f"{class_name}Created",
            fields={f"{slug}_id": id_field, "name": name_field},
        ),
        # The class and the slug do not always round-trip: ``aB`` gives class
        # ``AB`` and slug ``a_b``, while ``AB`` alone gives ``ab``. Passing the
        # slug keeps the generator on the same directory and id-field prefix.
        slug=slug,
    )

    try:
        return generate_slice_plan(fragment, package, project_root=project_path)
    except SliceGeneratorError as exc:
        # Callers catch ``AddPlanError`` and report a usage error, so a generator
        # rejection must arrive as one. The generator rejects an aggregate named
        # for a symbol that the generated code imports.
        raise AddPlanError(str(exc)) from exc


def _resolve_project(project_path: str) -> tuple[str, str]:
    """Return ``(package, domain_var)`` for a project's ``src/`` tree.

    Finds the single ``src/<package>/domain.py`` and reads the variable bound to
    its ``Domain(...)`` call. It imports nothing. Unlike runtime
    discovery in ``derive_domain``, it ignores ``PROTEAN_DOMAIN`` and the
    ``path:instance`` selector.

    Raises:
        AddPlanError: ``src/`` is missing, there is not exactly one
            ``domain.py`` candidate, or ``domain.py`` binds no ``Domain``.
    """
    src = Path(project_path) / "src"
    if not src.is_dir():
        raise AddPlanError(
            f"No 'src' directory under {project_path!r}. Run 'add' from a project "
            "root generated by 'protean new'."
        )

    candidates = sorted(
        child
        for child in src.iterdir()
        if child.is_dir() and (child / "domain.py").is_file()
    )
    if not candidates:
        raise AddPlanError(
            f"No 'src/<package>/domain.py' found under {project_path!r}. "
            "The project must have a composition root (see ADR-0030)."
        )
    if len(candidates) > 1:
        names = ", ".join(candidate.name for candidate in candidates)
        raise AddPlanError(
            f"Found more than one 'src/<package>/domain.py' under {project_path!r} "
            f"({names}). 'add' targets a single composition root."
        )

    package_dir = candidates[0]
    package = package_dir.name
    domain_var = _read_domain_variable(package_dir / "domain.py")
    return package, domain_var


def _read_domain_variable(domain_py: Path) -> str:
    """Return the name of the top-level variable bound to a ``Domain(...)`` call.

    Reads the module with :mod:`ast` only, so a ``domain.py`` that imports heavy
    or uninstalled dependencies still resolves.

    Raises:
        AddPlanError: The file cannot be read or parsed, or binds no ``Domain``
            at module level.
    """
    try:
        tree = ast.parse(domain_py.read_text(encoding="utf-8"), filename=str(domain_py))
    # ``read_text`` raises ``UnicodeDecodeError`` for a file that is not valid
    # UTF-8. A bad encoding is a usage error, so it gets the same message.
    except (OSError, SyntaxError, UnicodeError) as exc:
        raise AddPlanError(f"Could not read {domain_py}: {exc}") from exc

    for node in tree.body:
        target_name: str | None = None
        value: ast.expr | None = None
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name):
                target_name = target.id
                value = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target_name = node.target.id
            value = node.value

        if target_name is not None and value is not None and _is_domain_call(value):
            return target_name

    raise AddPlanError(
        f"{domain_py} does not construct a Domain at module level. "
        "Expected a line like `<name> = Domain(name=...)`."
    )


def _is_domain_call(value: ast.expr) -> bool:
    """Return whether *value* calls ``Domain``, by bare name or as an attribute.

    Matches on the name ``Domain`` only, so a call through an import alias such
    as ``D(...)`` is not recognized. A ``protean new`` project always writes the
    bare ``Domain(...)`` form.
    """
    if not isinstance(value, ast.Call):
        return False
    func = value.func
    if isinstance(func, ast.Name):
        return func.id == "Domain"
    if isinstance(func, ast.Attribute):
        return func.attr == "Domain"
    return False
