# Plan: #2565 Rewrite embedded value objects and associations in `protean upgrade`

- **Eligible:** yes
- **Tier:** hard
- **Oracle:** `uv run pytest tests/upgrade tests/cli/test_upgrade_rewrite.py tests/cli/test_upgrade.py --sqlite` passes with one test per acceptance criterion, the SQLite child-row load test included (it must run, so confirm it is not in the skipped list). `uv run protean test` passes. `git diff --stat origin/main -- tests/field/test_referenced_as_in_reference_field.py tests/entity/associations/test_typed_annotation_associations.py src/protean/fields src/protean/core` is empty. `git diff origin/main` shows no change to a public signature or default outside the new finding code.
- **PR body:** none

## Approach

The blockers #2563, #2564, #2538, #2537 and #2545 are closed and merged. `field(via=...)`, quoted child and value object annotations, and the `_from_annotation` link rule all exist at HEAD. Every Decisions entry is a constraint. No open question remains.

**1. Resolve classes and associations across the project (new module, e.g. `src/protean/upgrade_rewrite/associations.py`).**
- Resolve a target: a bare or dotted name through `Elements.find` (`elements.py`), which already follows imports, aliases and re-exports. A quoted name resolves in the same module, then through the module's import, then to the only class of that name among `project.sources` whose `folder_domains` equal the current file's non-empty `folder_domains`. No match or several gives a left-unchanged reason.
- Resolve the element kind of a target. `Elements.kind` follows bases in one module only. Follow an imported project base through `Elements.find` too. Keep the behaviour of existing callers unchanged, or prove any change with the existing tests.
- Read a class's identifier: the field declared with `identifier=True`, else `id`. Its identifier attribute is `referenced_as` when set. Read the old call, the annotated-call style, and the new forms `field(identifier=True)` and `auto(identifier=True)`.
- Compute the link name: a literal `via`, else `<underscore(parent)>_<identifier attribute>` for an old association, and `<underscore(parent)>_id` for one already in the new form. Use `protean.utils.inflection.underscore`.
- Build the index of associations once per `Project`, cached the way `calls_elsewhere` is. It lists parent class, field, child class, link name and form (old or new).

**2. Settle each parent and child pair as one unit.** One function decides the outcome that every site in the pair reads, whichever file is processed first:
- Parent association rewritten, and every child link declaration deleted; or
- every site in the pair left unchanged, each with its own finding.

A pair is left when any member cannot be written. This includes local reasons in the other module: unpacked arguments, a conditional import, two calls in one statement, a `field` name clash. A half-rewritten pair raises at class creation or loads empty child lists. `Project.parse` caches the original source, so all decisions in a run read the text from before the rewrite.

**3. Extend the field-form pass (`field_form.py`).**
- Move `ValueObject`, `HasMany`, `HasOne` and `Reference` into the kinds that `_calls` collects. `Custom`, `ValueObjectFromEntity` and `ValueObjectList` stay as they are (#2566 and #2568 cover the first two).
- Add `protean.fields.embedded` and `protean.fields.association` to the recognised modules, for resolution and for `_remove_imports`.
- Add positional names (`value_object_cls`, `to_cls`) and per-kind handling of `referenced_as`: dropped on `HasMany` and `HasOne`, used as the field name on `Reference`, still a left-unchanged reason on `ValueObject` and scalars (#2567 owns those).
- Accept a value object item in `_protean_item` and in `Dict(value_type=...)`. A `Dict` value type that is not a value object stays left.
- `HasMany` and `HasOne` consume `required`, because `main` ignores it. An option that a child entity field refuses (`_LIST_OPTIONS` and `_SINGLE_OPTIONS` in `fields/child.py`) leaves the call.
- Write `via` after the source options and before `default_factory` or `default`, and only when the link name differs from `<parent>_id`.
- Let the rendered target name differ from the source target, for `Reference`.
- Quote string targets: `"X | None"` whole when optional, `list["X"]`, `dict[str, "X"]`, `"X"` when required.
- For a required `Dict` of value objects, `FIELD_REFUSES_EMPTY` names `{}` only, since that field never took a list.

**4. `Reference` to another aggregate.** The identifier annotation comes from the target's declaration: `String` and `Text` give `str`, `Integer` gives `int`, and `Auto`, `Identifier` and the implicit `id` go through `identity_settings` for the target's file, with `Auto(identity_type=...)` and `Auto(increment=True)` as the Decisions state. Reuse `TypeNames.identity`, and share one identity-type rule with `field_roles.py`. Emit `REFERENCE_ATTRIBUTE_REMOVED` (new code and title in `findings.py`), `FIELD_HOLDS_UUID` and `FIELD_HOLDS_INT` exactly as the Decisions entry lists. Unreadable settings leave the call.

**5. Deleted child declarations.** Delete the whole statement, trailing comment included. Its finding is `OLD_FIELD_FUNCTION` with a fix that says to delete the line. A class body left with no statement gets `pass`. Compute that over all deletions in the class together. `ClassFormPass._delete` and `_sole_statement` handle one deletion at a time. Extract shared code where it fits.

**6. Class-form pass (`class_form.py`).** It must know which `ValueObject` calls the field pass rewrites before it sets `alias_field` and renames loads. Give `ModuleContext` the spans of rewritten field statements, computed before `ClassFormPass` runs. The class pass then renames only loads outside those spans, and adds `ValueObjectField` only when one is left. Keep the order of findings in the output. `field_form` imports `class_form`, so avoid an import cycle.

**Assumptions to carry into the implementation report**
- Two old associations of one parent that name one child and one link are left and reported. `main` accepts them, and the new form raises `IncorrectUsageError` at init (probed at HEAD).
- A quoted target written as a dotted path (`HasMany("shop.orders.Item")`) is left and reported. The new form raises `ConfigurationError` at init for a dotted quoted name (probed at HEAD).
- An association declared on a class that other project classes extend, or on an abstract class, is left when its default link does not end in `_id`. `main` builds the default link from the concrete subclass name (probed: `book_isbn` for `Book(Base)`), so one `via` on the base cannot keep it.
- When a class declares no identifier in its body, its project base classes are read too. Stopping at the body would give the link name `<parent>_id` for an inherited `isbn` and load every child list empty.
- A quoted name in a file outside every domain folder resolves only in its own module or through its import.
- A target whose kind the source does not settle is left and reported.
- The link declaration is left, with its parent association, when it is the child's own identifier, or when a base class of the child declares it. Deleting the first removes the child's identity, and the second is not in the child's body.
- An application import that the rewrite leaves unused (such as `Customer`) stays. #2563's import rule covers Protean field functions only.

## Files to change
- `src/protean/upgrade_rewrite/associations.py` (new): class resolution, identifier and link names, the project index, and the pair decision.
- `src/protean/upgrade_rewrite/field_form.py`: the new kinds, options, quoting, `via`, deletions, imports. Put the new rules in their own functions or module, because this file already has 1379 lines and the complexity check applies.
- `src/protean/upgrade_rewrite/field_roles.py`: the shared identity-type rule and held-type findings for a `Reference`.
- `src/protean/upgrade_rewrite/elements.py`: kind lookup through an imported base, if it fits here.
- `src/protean/upgrade_rewrite/class_form.py` and `src/protean/upgrade_rewrite/__init__.py`: skip rewritten `ValueObject` calls, and no unneeded alias.
- `src/protean/upgrade_rewrite/imports.py`: only if the alias handling needs it. `FIELD_MODULES` here lacks `protean.fields.basic`, which also exports the `ValueObject` field.
- `src/protean/upgrade_rewrite/findings.py`: `REFERENCE_ATTRIBUTE_REMOVED`, title "Reference attribute and keyword removed".
- `tests/support/upgrade_trees/`: a new old and expected tree for associations, plus single-case modules.
- `tests/upgrade/test_association_pass.py` (new): the acceptance criteria. Reuse `tests/support/upgrade_roles.py` where it fits.
- `tests/upgrade/test_field_form_pass.py`: `test_value_object_item_and_value_types_are_left` and `test_value_object_alias_survives_merged_import_edits` now expect the rewrite. Add the new code to `BEHAVIOUR_CODES`.
- `tests/cli/test_upgrade_rewrite.py`: `test_value_object_field_is_aliased` changes, because `money.py` and `embedded.py` keep no `ValueObject` call. Keep one alias case whose call is left, such as a target that is absent from the source.
- `tests/support/upgrade_trees/round_trip_class_form/shop/orders.py` and `round_trip_registry.json`: `shipping` and `items` take the new form. Regenerate them through the existing test path and read the diff.
- `docs/reference/cli/upgrade.md`: a section with each form before and after, the `via` rule, the deleted child lines and each reported case. Correct the intro list of old forms, "The `ValueObject` field", the recognised import modules, and the left-unchanged entries on value objects, associations and `value_type`.
- `docs/reference/migration/v0-19.md`: extend the "`protean upgrade` rewrites field functions" row if its text excludes these forms.
- `changes/2565.added.md`: one line, in the style of `changes/2564.added.md`.

## Test plan
- One test per acceptance criterion, with the exact lines and findings that the issue gives. "No other finding" criteria assert the full set of codes at the line.
- Round trip: the old tree rewrites to the expected tree byte for byte, loads in a subprocess, a second run changes no file, `--check` on the old tree lists every form by module and line and writes nothing, and `--check` on the rewritten tree lists none.
- SQLite load test (`sqlite` marker): store rows with the old `Book` and `Comment` classes keyed by `isbn`, load with the rewritten classes from the same file, and assert a non-empty, complete `Book.comments` for each book. Include a parent keyed by `id`.
- Pair tests: parent and child in different modules, in both file orders. Run `upgrade` on the parent file alone, then on the child file alone, so the child's lines are deleted against a parent already in the new form.
- Negative pair tests: for each local reason that leaves one member, the other member is unchanged and reported.
- Every import style that the issue lists, for each of the four functions, with the import removed after the rewrite, and kept when a use remains or `__all__` exports the name.
- Element coverage: a value object field and a list on a command and an event, a child of an entity, one child class under two parents, and one parent with two lists of the same child (`posts_default`, `posts_custom`) where both link fields are deleted.
- `Reference`: each identifier kind on `string`, `integer` and `uuid` domains, `referenced_as` on the reference and on the target identifier, `required=True`, `unique=True` with no length (left by #2563's rule), unreadable settings, and a class that already declares the new field name (left).
- One test for each entry under Assumptions, and for each left-unchanged site in the Decisions.
- A class whose only statements are deleted declarations gets `pass`, and the rewritten module imports.

## Risks / watch-for
- **Silent data loss:** a wrong or missing `via` loads every child list empty with no error. Attack the link name with inherited identifiers, `referenced_as` on the identifier, acronym class names (`HTTPOrder`), a non-literal `via`, and `via=None`.
- **Values that the new form refuses for `via`:** a name with `__`, a non-identifier, or the parent object's own name raise. Leave the pair.
- **Overlapping edits:** a `ValueObject` rename from the class pass inside a statement that the field pass replaces corrupts the text. Check a module with one rewritten and one left `ValueObject` call.
- **Shadowing:** a target name that the class body, an enclosing function or a later module statement rebinds must not resolve to the wrong class. Test classes declared inside functions too, since the later test conversions run on them.
- **Child name clashes:** the framework adds `<parent>` and the link to the child. A child method, property or non-`Reference` field with either name raises after the rewrite, so leave the pair.
- **Indexes:** an `indexes` option that names a `Reference` field (`buyer`) breaks when that field goes. Leave the call when an index names it or cannot be read.
- **Finding count:** `List(content_type=ValueObject(X))` gives one `OLD_FIELD_FUNCTION`, for the outer call.
- **Exit codes:** a run with only rewritten forms and behaviour findings exits 0. A left form exits 1.
- **Never-touch list:** no edit to `pyproject.toml`, `uv.lock` or `.github/` is needed.
