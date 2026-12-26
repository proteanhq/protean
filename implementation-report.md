# Implementation report: #2565

## What changed and why

- `upgrade_rewrite/field_names.py` (new): finds the old field calls of a module and resolves field names. The code moved out of `field_form.py`, so the field pass and the association index share it. It adds `protean.fields.association` and `protean.fields.embedded` to the recognised modules.
- `upgrade_rewrite/classes.py` (new): resolves a class name across modules, and reads its element kind, bases, subclasses and identifier.
- `upgrade_rewrite/associations.py` (new): indexes each parent field and the link declarations of its child, once per project. It decides each connected group as one unit: every line changes, or every line stays with a finding.
- `upgrade_rewrite/field_form.py`: writes the new statements for `ValueObject`, `HasMany`, `HasOne` and `Reference`, accepts value object items in `List` and `Dict`, and deletes a child's link lines.
- `upgrade_rewrite/field_roles.py`: one rule gives the identity type of a link to an identifier.
- `upgrade_rewrite/__init__.py` and `class_form.py`: the field pass runs first, so the class pass skips the `ValueObject` calls that the field pass replaces. The class pass adds the `ValueObjectField` alias only when a use stays. The order of findings in the report is unchanged.
- `findings.py`: `REFERENCE_ATTRIBUTE_REMOVED`.
- Smaller helpers in `elements.py`, `scope.py`, `source.py`, `project.py` and `imports.py`.
- Tests: `tests/upgrade/test_association_pass.py`, an old and an expected tree, and a script that stores and loads SQLite rows. Four existing expectations changed because `money.py`, `embedded.py`, `round_trip_class_form/shop/orders.py` and one message now take the new form. `round_trip_registry.json` did not change.
- Docs: `docs/reference/cli/upgrade.md`, `docs/reference/migration/v0-19.md`, `changes/2565.added.md`. The migration guide linked this issue for the rewrite of `shipping_address_city` keywords and attributes. This issue covers only the declarations, so the guide now says to change those uses by hand.

## Assumptions

- Two fields of one parent that read one link of one child are left. `main` accepts them, and the new form raises.
- A quoted `HasMany`, `HasOne` or `ValueObject` target written as a dotted path is left. The new form raises on it.
- An association on an extended or abstract class is left when a link does not end in `_id`, because each subclass has its own link name.
- An identifier that a project base class declares names the link. A base class outside the project leaves the site.
- A quoted name outside every domain folder resolves only in its own module or through its import.
- A target whose element kind the source does not state is left.
- A link that is the child's own identifier, or that a base class of the child declares, leaves the whole group.
- An application import that the rewrite leaves unused stays.
- `main` ignores `min_length`, `max_length`, `validators`, `frozen` and `init` on an association. The pass keeps the ones that the new field accepts, so they now take effect. The docs say so.
- Validators on a rewritten `Reference` now receive the identifier. The finding says so.
- A plain annotated child field with the link's name is deleted too, because the new parent field raises on it.
- `renamed_from` on a `Reference` leaves the call, because it names an old field and the new field has the link's name.

## Deliberately NOT done (and why)

- `Custom`, `ValueObjectFromEntity` and `ValueObjectList` stay as they were. Other issues cover them.
- Code that reads a removed attribute, such as `order.buyer`, is not rewritten. The finding names the attribute.
- The full test suite was not run in this session.

## Weak spots / where a reviewer should push

- A run on one file of a pair writes only that file, and the pair does not load until the other file is run too. The docs say so, and a test covers both orders.
- `Links` reads every class of the project at the first field pass. Its cost on a large project was not measured.
- A comment on the line above a deleted declaration stays.
- Two `Reference` fields of one class whose `referenced_as` names are equal would both take that name. No check covers it.
- Findings on calls that stay print the old text. The class pass can still rename `ValueObject` to `ValueObjectField` on such a line, as it did before.

## Checks run

- `tests/upgrade`, `tests/cli/test_upgrade_rewrite.py` and `tests/cli/test_upgrade.py` with `--sqlite`: passed. The only skips need PostgreSQL.
- The new test file against the source from before this change: 159 of 160 tests fail. The one that passes, `test_a_child_named_outside_an_element_adds_no_link`, guards against deleting too much.
- Ruff, mypy on `upgrade_rewrite`, complexipy and `mkdocs build --strict`: passed.
- The tests that read `upgrade.md` or `v0-19.md`: the migration, class-form, port-name and database-guide tests passed. `tests/adapters/database/sqlalchemy_repo/postgresql/test_postgresql_typed_list_columns.py` needs PostgreSQL and was not run.
- No change under `src/protean/fields`, `src/protean/core`, `tests/field/test_referenced_as_in_reference_field.py` or `tests/entity/associations/test_typed_annotation_associations.py`.

## Fix pass, 2026-12-25 (quality gate findings)

- **Import bug the doc-claim check found:** a module with a `@shop.value_object` class and an unused `ValueObject` field import kept that import after the new base import, so the field took the name of the base. `class_form.py` now removes the import when no use is left. Two tests cover the unused import and a use that is no call. With the source change reverted, the unused-import test fails.
- **`tests/adapters.toml`:** lists `test_association_pass.py` under `sqlite`.
- **Code in strings:** the test modules moved from strings into `.py` files in `tests/support/upgrade_trees/association_cases/`. A test fills a `slot = "<name>"` line with the statement under test. No exemption was added.
- **Table cells in `upgrade.md`:** use `<code>` with the pipe entity.
- **Doc claims:** the other 16 cited claims were corrected in `upgrade.md`, docstrings and comments. One run of the check on that tree cited 6 claims (one carried forward), and those are corrected too. The check then refused a second run in this pass, so the final text is checked by hand against the code only.
- **Checks run:** the upgrade tests with `--sqlite`, the adapter manifest, code-in-strings, docs table and changelog tests passed (5 PostgreSQL tests skipped). `test_affected.py` and `test_test.py` passed. Ruff, mypy on `upgrade_rewrite`, complexipy and `mkdocs build --strict` passed.

## Second fix pass, 2026-12-25 (doc claims)

- **The two gate claims in `upgrade.md`:** the aggregate rule now excludes a child's `Reference` to its parent. The `Index` rule now names only a `Reference` to another aggregate.
- **Five more claims from the one check run in this pass:** the two `Reference` table rows now give the type of the target's identifier. The quoted-name search is now documented as reading top-level class statements only, in `upgrade.md` and in two docstrings of `classes.py`.
- **Not checked by the tool:** the doc-claim check ran once, before the edits for those five claims. A run of `protean upgrade` on a sample project confirmed the text: an integer identifier, a class nested in an `if` block, a `ValueObject` in an `Index`, an indexed `Reference` to an aggregate and an indexed child `Reference`.
- **Behaviour a reviewer may question:** the quoted-name search does not count a nested class of the same name, so it can still pick the top-level one.
- **Checks run:** `test_association_pass.py`, `test_upgrade_rewrite.py`, `test_upgrade.py`, `test_uow_upgrade_checks.py` and two tests of the doc pages passed. Ruff, mypy on `upgrade_rewrite` and `mkdocs build --strict` passed. No code behaviour changed, so no test was added.

## Oracle (the driver's quality gate will run it)

`uv run pytest tests/upgrade tests/cli/test_upgrade_rewrite.py tests/cli/test_upgrade.py --sqlite`, with the SQLite child-row test not skipped, then `uv run protean test`.

## PR body sections

None.

## Third fix pass, 2026-12-25 (adversarial review and doc claims)

Each finding from 1 to 20 is fixed. Finding 21 needed no change.

- **1, 2, 18 (identifier):** `field_values.py` (new) follows a class-body name to the field call it stands for, through assignments, imports, re-exports and star imports. `code = CODE` now keeps `order_code`. A value the source does not settle (a project function, a conditional expression, a tuple assignment, a name from another package) leaves the site. So does a base class from a star import that is not Protean's. The last statement that binds a name decides what the name is.
- **3:** the indexes of each project class that extends the holder count, and those of a `register()` call in another module. This covers text fields such as `String()` too.
- **4, 7, 16 (names):** the pass leaves a new field name or a `via` that the new form cannot take, and two `Reference` fields that become one name.
- **5, 6 (groups):** a parent field that the pass cannot rewrite now stops another field that can read the same link. Associations whose children extend one another change in one run.
- **8:** a quoted name that is an import alias of a class with another name is left. The issue says a quoted name resolves through its import, and `main` looks it up in the registry. The two rules disagree only for an alias.
- **9, 14:** documented in `upgrade.md`. The `REFERENCE_ATTRIBUTE_REMOVED` fix names the fact event and the value object copy. The `default` of a `ValueObject` is documented only, with no finding at the line.
- **10, 11, 12, 20 (tests):** added or corrected.
- **13:** the four messages now give advice that fits the case.
- **15, 17, 19:** fixed in the code, except the two sentences of finding 19, which are fixed in `upgrade.md`.

### Assumptions
- An annotation that names a type from outside the project declares no identifier. `upgrade.md` says so.
- A class has one identifier, so a settled one means that an unsettled value beside it is no identifier.
- A `Reference` name that equals an attribute of every entity (`copy`, `json`, `to_dict`) is left, although some of these load.

### Checks run
- `tests/upgrade`, `test_upgrade_rewrite.py` and `test_upgrade.py` with `--sqlite`, and the adapter manifest, code-in-strings and docs tests: passed. The skips in the upgrade tests need PostgreSQL. Ruff, mypy on `upgrade_rewrite`, complexipy and `mkdocs build --strict` passed.
- With the old source, 53 of the 86 tests added first fail. The other 33 guard behaviour that was right before. 16 mutants of the new source ran: 15 failed a test. The survivor (a method body that reads a deleted name) led to a corrected test, and that mutant was not run again.
- `protean upgrade --check` on a copy of `tests/entity`, `tests/aggregate` and `tests/field`: the old and the new source both list 2373 forms, in about 45 seconds each. The lines that differ in the compared output differ in wording.
- **Doc-claim check:** one run, after the first commit of this pass, cited one claim: the identity type of an `Identifier`. `Identifier` refuses `identity_type`, so the doc was right, and the code now reads that option on `Auto` only. The check was not run again after that edit.

### Weak spots
- `protean upgrade --check` on the whole `tests` folder takes about five minutes of processor time. A profile of the sample puts most of the time in `DefaultSorter`, which each field statement builds again. This was so before this pass.
- A replay of stored fact events was not run.

## Fourth fix pass, 2026-12-25 (doc claims)

- **Names the new statements use (`associations.py`, two gate claims):** `referenced_as="datetime"` was rewritten to a field that hid the module from a later `datetime.datetime` annotation. The pass now also leaves a `Reference` whose new field name is `datetime`, `decimal`, `typing` or `Any`, a name the module imports (such as `dt` in `import datetime as dt`), or a name another statement of the class body reads. `upgrade.md` lists the rule.
- **Identity type of an `Identifier` (one gate claim, carried forward):** the third pass had already fixed the code. `Identifier(identity_type=...)` raises `TypeError`, run in this pass. The gate repeats a finding until its doc paragraph changes. The table now has a missing row for annotated identifiers and says "Any other `Auto`".
- **`ValueObject` default (new claim from this pass's check):** `upgrade.md` said 0.18 ignored it. A run of the v0.18.0 source showed that 0.18 applied the default to a passed or assigned `None` and ignored it when the argument was omitted. The new field does the reverse, also run. The page now says so.

### Assumptions
- A `Reference` is left when its new name matches any import of the module, even one that no field statement reads. Leaving it is safe, and the finding names the clash.

### Checks run
- `tests/upgrade`, `test_upgrade_rewrite.py` and `test_upgrade.py` with `--sqlite`: 1093 passed, 5 skipped (PostgreSQL). After the reformat, `test_association_pass.py` ran again: 257 passed.
- With the old `associations.py`, 7 of the 9 new test cases fail. The `uuid` case was already refused, and the other is the negative case, which must be rewritten.
- The tests that read the doc pages, ruff, mypy on `upgrade_rewrite`, complexipy and `mkdocs build --strict`: passed.
- **Doc-claim check:** one run, after the first commit. It cleared all three gate claims and cited the `ValueObject` default. The tool refused a second run, so that corrected paragraph is unchecked by the tool.

### Weak spots
- The `default` of a `ValueObject` changes when it applies, and no finding marks the line. Only `upgrade.md` says so.

## Fifth fix pass, 2026-12-25 (doc claims and test suite)

- **Four gate claims in `upgrade.md`:** corrected and checked by running `protean upgrade` on sample modules. They cover the blank lines around a deleted declaration, a field call outside a class field statement, a `required` value that is no constant, and `None` on a `ValueObject` with a default. A new field with a default other than `None` raises `ValidationError` for a passed or assigned `None`.
- **Code bug found by this pass's doc-claim check (three new claims):** the pass read only the positional arguments of an `Index`. It rewrote a `Reference` named in `include=` or `where=`, and the index kept a field name that no longer exists. `field_form.py` now leaves such a `Reference`. It also leaves one when an `Index` argument is a name or an unpacked value, because the source does not show which field the index names.
- The length rule for a `str` still reads the key columns only. `core/index.py` says an `include` column is no part of the key. The docs now say "key column".

### Test suite failures in the gate
- **SQL Server (68 failures and errors in "Full Matrix: services", 691 errors in the conformance suite):** the cause is this machine. A direct `pyodbc` connection, with no Protean code, fails with "OpenSSL library could not be loaded, make sure OpenSSL 1.0, 1.1, or 3.0 is installed". Homebrew's default `openssl` link points to 4.1.1, and 3.5.10 is installed beside it. That link is the likely cause and was not tested. No commit on this branch can clear these failures, and nothing on the machine was changed. The next full run fails the same way until the driver can load OpenSSL 3.
- **`tests/test_test_map.py::test_a_change_during_the_run_leaves_no_maps`:** failed once in the gate, where the inner pytest run exited 1. It passed in five runs in this pass, three of them with 12 workers. The branch changes neither that test nor `scripts/test_map.py`. The cause of the one failure is unknown.

### Assumptions
- `Index(NAME)` now counts as unreadable for `String`, `Text`, `Identifier` and `Auto` too. A field with no maximum in such a class is left, as the docs already said for an unreadable `indexes` value.

### Checks run
- `test_association_pass.py` 270 passed. The rest of `tests/upgrade`: 621 passed, 5 skipped (PostgreSQL). `test_upgrade_rewrite.py`, `test_upgrade.py` and the docs tests without `test_docs_src_runs.py`: 1030 passed. Mypy, ruff, complexipy and `mkdocs build --strict` passed.
- With the old `field_form.py`, the 10 new cases that must be left fail. The 3 cases that must be rewritten pass on both versions.
- **Doc-claim check:** one run, after the first commit. It cleared the four gate claims and cited the three `Index` claims. The tool refused a second run, so the final text is unchecked by the tool.
- The full test suite was not run in this pass.

## Sixth fix pass, 2026-12-25 (doc claim and test suite)

No code behaviour changed in this pass.

- **Gate claim (`_EMBEDDED_OPTIONS` in `field_form.py`):** the comment said the new form takes each option in the set. It now says the pass reads them on a `ValueObject` call, and that a true `identifier` leaves the call unchanged. `upgrade.md` now lists `ValueObject` and `Reference` among the calls that `identifier=True` leaves. A new test case covers `Reference`, and `ValueObject` already had one.
- **Four new claims from this pass's doc-claim check:** each was right about the text. Two rules in `upgrade.md` now name their scope: the options that leave a `Reference` apply to one that names another aggregate, and a read of a link name counts when the child declares that name. A run on a sample module matched both. The docstrings of `field_calls` and `_combine` are corrected.

### Test suite failures in the gate
- Each failure in the gate's rerun is a SQL Server test, and the logs show the ODBC driver failing to load OpenSSL.
- **Cause, now tested:** Homebrew's default `openssl` link points to 4.1.1, which the driver does not accept. With `DYLD_LIBRARY_PATH=/opt/homebrew/opt/openssl@3/lib` set for one process, the driver connects.
- With that variable set: the SQL Server conformance suite gave 685 passed and 19 skipped, `tests/adapters/database/sqlalchemy_repo/mssql` gave 34 passed, and the `mssql` case of `test_every_example_runs_and_initializes` passed. The failed SQL Server tests outside these three were not run this way.
- Nothing on the machine was changed, so the gate fails the same way until the driver finds OpenSSL 3. macOS drops the variable when a system binary such as `/usr/bin/timeout` or `make` starts the process, so set it on the Python process itself.

### Checks run
- `tests/upgrade`, `test_upgrade_rewrite.py` and `test_upgrade.py` with `--sqlite`: 1107 passed, 5 skipped. The docs tests without `test_docs_src_runs.py`, with `test_uow_upgrade_checks.py`: 3465 passed, 114 skipped. Ruff, mypy on `upgrade_rewrite` and `mkdocs build --strict` ran too.
- The new test case passes on the old source, because it guards behaviour that was already right.
- **Doc-claim check:** one run, after the first commit. It cleared the gate claim and cited the four above. It was not run again, so the final text is unchecked by the tool.
- The full test suite was not run.

## Resume run, 2026-12-25 (no code change)

The branch already satisfies the current plan, and the issue thread holds no new decision. This run made no commit. The sections above come from the earlier runs on another machine.

### Why the last gate failed
- The SQL Server ODBC driver on that machine could not load OpenSSL (fifth and sixth passes above).
- On this machine the driver loads. A login with a deliberately wrong password reached the server at `localhost:51433`, and the server refused the login. The SQL Server tests themselves were not run in this session.

### Checks run on the rebased branch
- The oracle's first command, under `coverage run`: 1107 passed, 5 skipped. The 5 skips are PostgreSQL tests in `tests/upgrade/test_upgrade_checks.py`, so the SQLite child-row test ran.
- The adapter manifest test and four sets of docs tests (`tests/docs/reference/migration`, `test_no_removed_port_names.py`, `test_pages_use_the_class_form.py`): 306 passed, 1 skipped (Elasticsearch).
- Ruff check and format on the changed files, mypy on `upgrade_rewrite`, and `mkdocs build --strict`: passed.
- `git diff --stat origin/main` is empty for `src/protean/fields`, `src/protean/core`, the two test files that the plan protects, `pyproject.toml`, `uv.lock` and `.github`.

### Not run
- The full test suite (`uv run protean test`), which the gate runs next.
- The doc-claim check. The four sentences corrected in the sixth pass are still unchecked by the tool.
- The one-time failure of `tests/test_test_map.py::test_a_change_during_the_run_leaves_no_maps` still has no known cause. That test was not run here.

## Seventh fix pass, 2026-12-25 (doc claims)

No code behaviour changed in this pass.

- **Gate claim (`upgrade.md`, `part_of` that the command cannot resolve):** the rule now covers an entity that takes the `Reference` from a base class, and an entity with no `part_of`. A new test covers a plain base class of both kinds of entity. With `_parent_reason` changed to check only the holding class, both cases fail.
- **Two new claims from this pass's doc-claim check (`upgrade.md` and the docstring of `Classes.identifier`):** both said that any base class outside the project leaves the identifier unsettled. Bases from Protean, the builtins and the standard library settle it. Both texts now say so. Two new tests cover a base from `abc` and a base from another package.

### Checks run
- `test_association_pass.py`, `test_uow_upgrade_checks.py` and `tests/docs/reference` with `--sqlite`: 909 passed, 61 skipped. The two tests on imported bases were added afterwards and pass. They guard behaviour that was already right, so they also pass on the old source.
- `test_upgrade_rewrite.py` and the docs tests that scan pages passed before the second commit. Ruff, mypy on `upgrade_rewrite` and `mkdocs build --strict` passed.
- **Doc-claim check:** one run, after the first commit. It cleared the gate claim and cited the two above. The tool refused a second run, so the final text of those two is unchecked by the tool.
- The full test suite was not run.

## Eighth fix pass, 2026-12-25 (doc claims)

- **Two gate claims, one code bug (`associations.py`, `upgrade.md`):** `_WRITTEN_NAMES` lacked `date`, `Decimal` and `UUID`. The pass writes these names when the module's own names rule out `datetime.date`, `decimal.Decimal` or `uuid.UUID`. A `Reference` with `referenced_as="date"` was rewritten to a field that hid the type from the next annotation. The set now holds the three names, so the `Reference` is left and reported. The rule in `upgrade.md` was right, and now names `date` as an example.
- The other names that `field_types.py` can write were compared with the set. `Any`, `typing` and the module names were already in it. The `_protean_` aliases start with `_`, which another rule refuses.

### Checks run
- One new test with three cases. All three fail with the old `associations.py` and pass with the new one.
- **Doc-claim check:** one run on the committed change. It passed with no claim left.
- Ruff and mypy on `upgrade_rewrite` passed. The full test suite was not run in this pass.
- `tests/upgrade`, `test_upgrade_rewrite.py`, `test_upgrade.py` and `tests/docs/reference` with `--sqlite`: 1699 passed, 66 skipped. `mkdocs build --strict` passed.
